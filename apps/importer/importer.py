"""Import an Invision Power Board 4 database into the forum.

Forums, topics, posts and PM conversations keep their IPB ids as primary
keys, so old links such as ``/topic/123-some-title/`` keep working. Members
get new ids, with the IPB id stored in ``User.ipb_id``.

Every step upserts on the IPB id, so the import can be re-run: rows that
already exist are updated and new ones are added.
"""

import json
from decimal import Decimal
import re
import shutil
from collections import defaultdict
from pathlib import Path

from django.conf import settings
from django.core.management.color import no_style
from django.db import connection, transaction
from django.db.models import Count, OuterRef, Subquery

from apps.accounts.models import MemberGroup, User
from apps.addons.models import Addon
from apps.chat.models import Emoticon
from apps.donations import history as donation_history
from apps.donations.models import DonationSettings, Payment
from apps.events.models import Event
from apps.forums.models import (
    Attachment, Forum, ForumPermission, ForumRead, Post, PostReaction, PostRevision, Reaction, Topic, TopicRead,
    TopicSubscription,
)
from apps.forums import unread
from apps.messaging.models import Conversation, Message, Participant
from apps.downloads.models import Category as DownloadCategory
from apps.downloads.models import CategoryPermission as DownloadPermission
from apps.downloads.models import Comment as DownloadComment
from apps.downloads.models import File as DownloadFile
from apps.downloads.models import Item as DownloadItem
from apps.gallery.models import Album as GalleryAlbum
from apps.gallery.models import Category as GalleryCategory
from apps.gallery.models import CategoryPermission
from apps.gallery.models import Comment as GalleryComment
from apps.gallery.models import Image as GalleryImage
from apps.ignoring.models import IgnoredMember
from apps.pages import motd
from apps.pages.models import MotdQuote, Page
from apps.polls.models import Choice as PollChoice
from apps.polls.models import Poll, Question as PollQuestion
from apps.polls.models import Vote as PollVote
from apps.polls.models import Voter as PollVoter

from django.utils import timezone
from django.utils.text import slugify

from .content import (
    CMS_TAG_RE, birthday_from, clean_ip, from_unix, id_list, ipb_array, ipb_datetime, media_prefix, password_for,
    rewrite_html,
)

STEPS = (
    "groups", "members", "forums", "topics", "posts", "edits", "polls", "attachments", "messages", "pages",
    "gallery", "downloads", "emoticons", "events", "reactions", "motd", "follows", "ignored", "reads", "moderation",
    "donations", "files", "recount",
)

# IPB add-on apps. Each is optional: it is skipped when left out of --addons
# or when its tables aren't in the dump, and its files are copied only when
# it is in --addon-files.
ADDONS = ("gallery", "pages", "downloads")

# IPB permission columns in core_permission_index, mapped to ForumPermission.
PERMISSION_COLUMNS = {
    "perm_view": "can_view",
    "perm_2": "can_read",
    "perm_3": "can_reply",
    "perm_4": "can_start_topics",
    "perm_5": "can_upload",
    "perm_6": "can_download",
}


def banned(temp_ban):
    """IPB's temp_ban: 0 none, -1 permanent, or the unix time a suspension ends."""
    value = int(temp_ban or 0)
    return value == -1 or value > timezone.now().timestamp()


class Importer:
    def __init__(self, source, log=print, batch_size=2000, old_urls=(), uploads_dir=None,
                 addons=None, addon_files=None, downloads_dir=None, forum_files=True):
        self.src = source
        self.log = log
        self.batch_size = batch_size
        self.old_urls = tuple(u for u in old_urls if u)
        self.uploads_dir = Path(uploads_dir) if uploads_dir else None
        self.downloads_dir = Path(downloads_dir) if downloads_dir else None
        self.addons = set(ADDONS if addons is None else addons)
        self.addon_files = self.addons if addon_files is None else set(addon_files) & self.addons
        self.forum_files = forum_files
        self.counts = {}
        self._words = None

    # Helpers ------------------------------------------------------------

    def words(self):
        """Group and forum names live in IPB's language table, not their own rows."""
        if self._words is None:
            where = (
                "word_key LIKE 'core_group_%' OR word_key LIKE 'forums_forum_%' "
                "OR word_key LIKE 'gallery_category_%' OR word_key LIKE 'downloads_category_%' "
                "OR word_key LIKE 'core_pfield_%'"
            )
            lang_id = None
            if self.src.has_table("core_sys_lang"):
                default = self.src.query("SELECT lang_id FROM {t:core_sys_lang} WHERE lang_default = 1")
                lang_id = default[0]["lang_id"] if default else None
            if lang_id is not None:
                where = f"({where}) AND lang_id = {int(lang_id)}"
            rows = self.src.query(
                f"SELECT word_key, word_default, word_custom FROM {{t:core_sys_lang_words}} WHERE {where}"
            )
            self._words = {r["word_key"]: (r["word_custom"] or r["word_default"] or "") for r in rows}
        return self._words

    def user_map(self):
        return dict(User.objects.filter(ipb_id__isnull=False).values_list("ipb_id", "pk"))

    def setting(self, key, default=None):
        if not self.src.has_table("core_sys_conf_settings"):
            return default
        rows = self.src.query(
            "SELECT conf_value, conf_default FROM {t:core_sys_conf_settings} WHERE conf_key = ?", (key,)
        )
        if not rows:
            return default
        return rows[0]["conf_value"] or rows[0]["conf_default"] or default

    def upsert(self, model, objs, unique_fields, update_fields):
        if objs:
            # MySQL/MariaDB's ON DUPLICATE KEY UPDATE has no conflict-target
            # syntax. Django requires unique_fields=None for that backend.
            conflict_target = (
                unique_fields if connection.features.supports_update_conflicts_with_target else None
            )
            model.objects.bulk_create(
                objs,
                update_conflicts=True,
                unique_fields=conflict_target,
                update_fields=update_fields,
                batch_size=self.batch_size,
            )

    def done(self, name, n):
        self.counts[name] = n
        self.log(f"  {name}: {n}")

    # Steps --------------------------------------------------------------

    def run(self, steps=STEPS):
        for step in STEPS:
            if step in steps:
                if step in ADDONS and step not in self.addons:
                    self.log(f"Skipping {step} (add-on not selected)")
                    continue
                self.log(f"Importing {step}...")
                with transaction.atomic():
                    getattr(self, f"import_{step}")()
        self.reset_sequences()
        return self.counts

    def import_groups(self):
        guest_id = int(self.setting("guest_group", 2) or 2)
        member_id = int(self.setting("member_group", 3) or 3)
        names = self.words()
        rows = self.src.query("SELECT * FROM {t:core_groups} ORDER BY g_id")
        used = set(MemberGroup.objects.exclude(ipb_id__isnull=False).values_list("name", flat=True))
        objs = []
        for i, row in enumerate(rows):
            name = (names.get(f"core_group_{row['g_id']}") or f"Group {row['g_id']}").strip()[:100]
            if name in used:
                name = f"{name} ({row['g_id']})"[:100]
            used.add(name)
            objs.append(
                MemberGroup(
                    ipb_id=row["g_id"],
                    name=name,
                    name_prefix=row.get("prefix") or "",
                    name_suffix=row.get("suffix") or "",
                    is_guest_group=row["g_id"] == guest_id,
                    is_default=row["g_id"] == member_id,
                    is_admin=bool(row.get("g_access_cp")),
                    is_moderator=bool(row.get("g_is_supmod")),
                    can_use_messages=bool(row.get("g_use_pm", 1)) and row["g_id"] != guest_id,
                    can_use_chat=row["g_id"] != guest_id,
                    can_view_members=bool(row.get("g_mem_info", 1)),
                    sort_order=i,
                )
            )
        self.upsert(
            MemberGroup, objs, ["ipb_id"],
            ["name", "name_prefix", "name_suffix", "is_guest_group", "is_default", "is_admin",
             "is_moderator",
             "can_use_messages", "can_view_members", "sort_order"],
        )
        self.done("groups", len(objs))

    def about_me(self):
        """Each member's IPB "About Me" profile field, as {member_id: html}.

        IPB 4 keeps it as a custom profile field: its name in the language
        table (core_pfield_<id>), the text in core_pfields_content.field_<id>.
        """
        if not (self.src.has_table("core_pfields_data") and self.src.has_table("core_pfields_content")):
            return {}
        names = self.words()
        field_ids = [
            int(key.rsplit("_", 1)[1]) for key, text in names.items()
            if re.fullmatch(r"core_pfield_\d+", key) and text.strip().lower() in ("about me", "about")
        ]
        existing = {r["pf_id"] for r in self.src.query("SELECT pf_id FROM {t:core_pfields_data}")}
        field_ids = [f for f in sorted(field_ids) if f in existing]
        if not field_ids:
            return {}
        column = f"field_{field_ids[0]}"
        rows = self.src.query(
            f"SELECT member_id, {column} AS about FROM {{t:core_pfields_content}} "
            f"WHERE {column} IS NOT NULL AND {column} <> ''"
        )
        return {r["member_id"]: rewrite_html(r["about"] or "", self.old_urls) for r in rows}

    def import_members(self):
        groups = dict(MemberGroup.objects.filter(ipb_id__isnull=False).values_list("ipb_id", "pk"))
        admin_groups = set(
            MemberGroup.objects.filter(is_admin=True, ipb_id__isnull=False).values_list("ipb_id", flat=True)
        )
        # Link accounts created by hand before the import (such as the admin
        # account) to the IPB member with the same name, instead of clashing.
        existing = {u.username.lower(): u for u in User.objects.filter(ipb_id__isnull=True)}
        about = self.about_me()
        secondary = []
        total = 0
        for rows in self.src.batches("core_members", "member_id", batch_size=self.batch_size):
            objs = []
            for row in rows:
                name = (row.get("name") or "").strip()[:150] or f"member{row['member_id']}"
                match = existing.pop(name.lower(), None)
                if match:
                    User.objects.filter(pk=match.pk).update(ipb_id=row["member_id"])
                group_ids = [row["member_group_id"], *id_list(row.get("mgroup_others"))]
                is_admin = any(g in admin_groups for g in group_ids)
                photo = row.get("pp_main_photo") or ""
                objs.append(
                    User(
                        ipb_id=row["member_id"],
                        username=name,
                        email=(row.get("email") or "")[:254],
                        password=password_for(row.get("members_pass_hash"), row.get("members_pass_salt")),
                        date_joined=from_unix(row.get("joined")) or from_unix(1),
                        last_login=from_unix(row.get("last_visit")),
                        last_activity=from_unix(row.get("last_activity")),
                        primary_group_id=groups.get(row["member_group_id"]),
                        title=(row.get("member_title") or "")[:255],
                        signature=rewrite_html(row.get("signature") or "", self.old_urls),
                        about_me=about.get(row["member_id"], ""),
                        avatar=f"ipb/{photo}" if photo and not photo.startswith("http") else "",
                        post_count=row.get("member_posts") or 0,
                        # -1 is a permanent ban; a time is a suspension until then
                        # (the "moderation" step turns that into one).
                        is_active=not banned(row.get("temp_ban")),
                        **birthday_from(row),
                        is_staff=is_admin,
                        is_superuser=is_admin,
                    )
                )
                secondary.append((row["member_id"], id_list(row.get("mgroup_others"))))
            # Passwords and admin rights are only set when a member is first
            # created, so a re-run never undoes changes made on the new site.
            self.upsert(
                User, objs, ["ipb_id"],
                ["username", "email", "date_joined", "last_activity", "primary_group",
                 "title", "signature", "about_me", "avatar", "post_count", "is_active",
                 "birthday_day", "birthday_month", "birthday_year"],
            )
            total += len(objs)

        users = self.user_map()
        through = User.secondary_groups.through
        through.objects.filter(user_id__in=users.values()).delete()
        links = [
            through(user_id=users[member_id], membergroup_id=groups[g])
            for member_id, group_ids in secondary
            for g in group_ids
            if member_id in users and g in groups
        ]
        through.objects.bulk_create(links, ignore_conflicts=True, batch_size=self.batch_size)
        self.done("members", total)

    def import_forums(self):
        names = self.words()
        rows = self.src.query("SELECT * FROM {t:forums_forums} ORDER BY id")
        objs = []
        for row in rows:
            fid = row["id"]
            parent = row.get("parent_id")
            objs.append(
                Forum(
                    id=fid,
                    ipb_id=fid,
                    name=(names.get(f"forums_forum_{fid}") or f"Forum {fid}")[:255],
                    description=rewrite_html(names.get(f"forums_forum_{fid}_desc", ""), self.old_urls),
                    slug=(row.get("name_seo") or "")[:255] or "forum",
                    parent_id=None if parent in (None, -1, 0) else parent,
                    is_category=parent in (None, -1, 0),
                    sort_order=row.get("position") or 0,
                    icon=f"ipb/{row['icon']}" if row.get("icon") else "",
                )
            )
        # Foreign keys are checked at commit, so child-before-parent order is fine.
        self.upsert(
            Forum, objs, ["id"],
            ["ipb_id", "name", "description", "slug", "parent", "is_category", "sort_order", "icon"],
        )

        groups = dict(MemberGroup.objects.filter(ipb_id__isnull=False).values_list("ipb_id", "pk"))
        forum_ids = {f.id for f in objs}
        perms = self.src.query(
            "SELECT * FROM {t:core_permission_index} WHERE app = 'forums' AND perm_type = 'forum'"
        )
        grants = defaultdict(dict)
        for row in perms:
            if row["perm_type_id"] not in forum_ids:
                continue
            for column, field in PERMISSION_COLUMNS.items():
                value = (row.get(column) or "").strip()
                allowed = groups.keys() if value == "*" else id_list(value)
                for g in allowed:
                    if g in groups:
                        grants[(row["perm_type_id"], groups[g])][field] = True
        ForumPermission.objects.filter(forum_id__in=forum_ids, group__ipb_id__isnull=False).delete()
        ForumPermission.objects.bulk_create(
            [
                ForumPermission(
                    forum_id=forum_id, group_id=group_id,
                    **{f: flags.get(f, False) for f in PERMISSION_COLUMNS.values()},
                )
                for (forum_id, group_id), flags in grants.items()
            ]
        )
        self.done("forums", len(objs))
        self.done("forum permissions", len(grants))

    def import_topics(self):
        users = self.user_map()
        forum_ids = set(Forum.objects.values_list("pk", flat=True))
        total = skipped = 0
        for rows in self.src.batches("forums_topics", "tid", batch_size=self.batch_size):
            objs = []
            for row in rows:
                # 'link' topics are the stubs IPB leaves behind when a topic moves.
                if row.get("state") == "link" or row.get("moved_to") or row["forum_id"] not in forum_ids:
                    skipped += 1
                    continue
                created = from_unix(row.get("start_date")) or from_unix(1)
                objs.append(
                    Topic(
                        id=row["tid"],
                        ipb_id=row["tid"],
                        forum_id=row["forum_id"],
                        title=(row.get("title") or "")[:255] or "(untitled)",
                        slug=(row.get("title_seo") or "")[:255] or "topic",
                        author_id=users.get(row.get("starter_id")),
                        author_name=(row.get("starter_name") or "")[:255],
                        created_at=created,
                        last_post_at=from_unix(row.get("last_post")) or created,
                        is_pinned=bool(row.get("pinned")),
                        is_locked=row.get("state") == "closed",
                        is_hidden=row.get("approved", 1) != 1,
                        view_count=row.get("views") or 0,
                        reply_count=max((row.get("posts") or 1) - 1, 0),
                    )
                )
            self.upsert(
                Topic, objs, ["id"],
                ["ipb_id", "forum", "title", "slug", "author", "author_name", "created_at",
                 "last_post_at", "is_pinned", "is_locked", "is_hidden", "view_count", "reply_count"],
            )
            total += len(objs)
        self.done("topics", total)
        if skipped:
            self.log(f"  skipped {skipped} moved-topic links or topics in missing forums")

    def import_posts(self):
        users = self.user_map()
        topic_ids = set(Topic.objects.values_list("pk", flat=True))
        total = skipped = 0
        for rows in self.src.batches("forums_posts", "pid", batch_size=self.batch_size):
            objs = []
            for row in rows:
                if row["topic_id"] not in topic_ids:
                    skipped += 1
                    continue
                objs.append(
                    Post(
                        id=row["pid"],
                        ipb_id=row["pid"],
                        topic_id=row["topic_id"],
                        author_id=users.get(row.get("author_id")),
                        author_name=(row.get("author_name") or "")[:255],
                        content=rewrite_html(row.get("post") or "", self.old_urls),
                        created_at=from_unix(row.get("post_date")) or from_unix(1),
                        edited_at=from_unix(row.get("edit_time")),
                        edited_by_name=(row.get("edit_name") or "")[:255],
                        edit_reason=(row.get("post_edit_reason") or "")[:255],
                        ip_address=clean_ip(row.get("ip_address")),
                        is_first_post=bool(row.get("new_topic")),
                        is_hidden=(row.get("queued") or 0) != 0,
                    )
                )
            self.upsert(
                Post, objs, ["id"],
                ["ipb_id", "topic", "author", "author_name", "content", "created_at", "edited_at",
                 "edited_by_name", "edit_reason", "ip_address", "is_first_post", "is_hidden"],
            )
            total += len(objs)
        self.done("posts", total)
        if skipped:
            self.log(f"  skipped {skipped} posts whose topic was not imported")

    def import_edits(self):
        """Post edit history, from IPB's edit log (core_edit_history).

        IPB only logs edits when "Log edits" is on in its settings, and may
        prune old entries, so a post's history can start part-way through.
        Each IPB entry holds the text before and after one edit; the text
        before becomes a saved version here.
        """
        if not self.src.has_table("core_edit_history"):
            self.log("  no core_edit_history table, skipping")
            return
        users = self.user_map()
        names = dict(User.objects.filter(ipb_id__isnull=False).values_list("ipb_id", "username"))
        post_ids = set(Post.objects.filter(ipb_id__isnull=False).values_list("pk", flat=True))
        total = skipped = 0
        # class is IPS\forums\Topic\Post; LIKE avoids backslash escaping that differs between databases.
        where = "class LIKE 'IPS%forums%Topic%Post'"
        for rows in self.src.batches("core_edit_history", "id", where=where, batch_size=self.batch_size):
            objs = []
            for row in rows:
                old = row.get("old") or ""
                if row.get("content_id") not in post_ids or not old.strip():
                    skipped += 1
                    continue
                member = row.get("member")
                objs.append(PostRevision(
                    ipb_id=row["id"],
                    post_id=row["content_id"],
                    content=rewrite_html(old, self.old_urls),
                    edited_at=from_unix(row.get("time")) or from_unix(1),
                    edited_by_id=users.get(member),
                    edited_by_name=(names.get(member) or "")[:255],
                    reason=(row.get("reason") or "")[:255],
                ))
            self.upsert(
                PostRevision, objs, ["ipb_id"],
                ["post", "content", "edited_at", "edited_by", "edited_by_name", "reason"],
            )
            total += len(objs)
        self.done("post edits", total)
        if skipped:
            self.log(f"  skipped {skipped} edits of posts that were not imported, or with no earlier text")

    @staticmethod
    def _keyed(value):
        """IPB's PHP arrays come back as dicts (or lists when keyed 0, 1, 2...), in key order."""
        if isinstance(value, list):
            value = dict(enumerate(value))
        if not isinstance(value, dict):
            return []
        def order(key):
            return (0, int(key)) if str(key).lstrip("-").isdigit() else (1, str(key))
        return [(str(k), value[k]) for k in sorted(value, key=order)]

    def import_polls(self):
        """Topic polls with their questions, choices and votes.

        IPB 4 keeps polls in core_polls; a topic points at its poll with
        forums_topics.poll_state. Each poll's "choices" column holds every
        question with its choices and vote totals, and core_voters lists who
        voted for what. Votes by members who weren't imported still count in
        the totals. Imported polls are rebuilt on every run, so votes cast here
        on an imported poll before the final import are replaced by IPB's.
        """
        if not self.src.has_table("core_polls"):
            self.log("  no core_polls table, skipping")
            return
        users = self.user_map()
        topic_ids = set(Topic.objects.values_list("pk", flat=True))
        topic_titles = {}
        poll_topic = {}
        try:
            rows = self.src.query("SELECT tid, title, poll_state FROM {t:forums_topics} WHERE poll_state IS NOT NULL")
        except Exception:  # noqa: BLE001 - no poll_state column: polls carry their own tid
            self.src.rollback()
            rows = []
        for row in rows:
            try:
                pid = int(row["poll_state"])
            except (TypeError, ValueError):
                continue  # IPB 3 left 'open'/'closed' here; those polls carry their own tid
            if pid > 0 and row["tid"] in topic_ids:
                poll_topic[pid] = row["tid"]
                topic_titles[row["tid"]] = row.get("title") or ""

        voters_by_poll = defaultdict(list)
        if self.src.has_table("core_voters"):
            for row in self.src.query("SELECT * FROM {t:core_voters}"):
                if row.get("poll"):
                    voters_by_poll[row["poll"]].append(row)

        # Polls made here on imported topics stay; imported ones are rebuilt.
        Poll.objects.filter(ipb_id__isnull=False).delete()
        taken = set(Poll.objects.values_list("topic_id", flat=True))
        polls = questions = votes = 0
        skipped = 0
        for row in self.src.query("SELECT * FROM {t:core_polls} ORDER BY pid"):
            pid = row["pid"]
            topic_id = poll_topic.get(pid) or (row.get("tid") if row.get("tid") in topic_ids else None)
            if topic_id is None or topic_id in taken:
                skipped += 1
                continue
            data = self._keyed(ipb_array(row.get("choices")))
            if not data:
                skipped += 1
                continue
            close_at = from_unix(row.get("poll_close_date")) if (row.get("poll_close_date") or 0) > 0 else None
            poll = Poll.objects.create(
                topic_id=topic_id, ipb_id=pid,
                title=((row.get("poll_question") or "").strip() or topic_titles.get(topic_id)
                       or Topic.objects.get(pk=topic_id).title)[:255],
                created_at=from_unix(row.get("start_date")) or timezone.now(),
                close_at=close_at,
                is_closed=bool(row.get("poll_closed")),
                public_votes=bool(row.get("poll_view_voters")),
            )
            taken.add(topic_id)
            polls += 1
            # (question key, choice key) -> Choice, and IPB's total for each.
            choice_map, ipb_totals = {}, {}
            for q_pos, (q_key, q_data) in enumerate(data):
                if not isinstance(q_data, dict):
                    continue
                question = PollQuestion.objects.create(
                    poll=poll, position=q_pos,
                    text=(str(q_data.get("question") or "").strip() or poll.title)[:255],
                    multiple=str(q_data.get("multi") or "0") not in ("0", "", "False"),
                )
                questions += 1
                totals = dict(self._keyed(q_data.get("votes")))
                for c_pos, (c_key, text) in enumerate(self._keyed(q_data.get("choice"))):
                    choice = PollChoice.objects.create(
                        question=question, position=c_pos, text=str(text or "").strip()[:255] or "-",
                    )
                    choice_map[(q_key, c_key)] = choice
                    try:
                        ipb_totals[choice.pk] = max(int(totals.get(c_key) or 0), 0)
                    except (TypeError, ValueError):
                        ipb_totals[choice.pk] = 0

            counted = defaultdict(int)
            known_voters = 0
            seen_users = set()
            for vrow in voters_by_poll.get(pid, []):
                user_id = users.get(vrow.get("member_id"))
                if not user_id or user_id in seen_users:
                    continue
                picked = []
                for q_key, value in self._keyed(ipb_array(vrow.get("member_choices"))):
                    values = value if isinstance(value, (list, dict)) else [value]
                    if isinstance(values, dict):
                        values = list(values.values())
                    for c_key in values:
                        choice = choice_map.get((q_key, str(c_key)))
                        if choice and choice not in picked:
                            picked.append(choice)
                if not picked:
                    continue
                seen_users.add(user_id)
                voter = PollVoter.objects.create(
                    poll=poll, user_id=user_id, voted_at=from_unix(vrow.get("vote_date")) or poll.created_at,
                )
                PollVote.objects.bulk_create(PollVote(voter=voter, choice=c) for c in picked)
                for c in picked:
                    counted[c.pk] += 1
                known_voters += 1
                votes += len(picked)

            # IPB's totals include voters whose accounts weren't imported.
            extras = []
            for choice in choice_map.values():
                choice.extra_votes = max(ipb_totals.get(choice.pk, 0) - counted[choice.pk], 0)
                if choice.extra_votes:
                    extras.append(choice)
            PollChoice.objects.bulk_update(extras, ["extra_votes"])
            try:
                total_voters = int(row.get("votes") or 0)
            except (TypeError, ValueError):
                total_voters = 0
            if total_voters > known_voters:
                poll.extra_voters = total_voters - known_voters
                poll.save(update_fields=["extra_voters"])
        self.done("polls", polls)
        self.log(f"  poll questions: {questions}, votes: {votes}")
        if skipped:
            self.log(f"  skipped {skipped} polls whose topic wasn't imported (or already has a poll)")

    def import_attachments(self):
        users = self.user_map()
        post_ids = set(Post.objects.values_list("pk", flat=True))
        post_for = {
            row["attachment_id"]: row["id2"]
            for row in self.src.query(
                "SELECT attachment_id, id2 FROM {t:core_attachments_map} WHERE location_key = 'forums_Forums'"
            )
        }
        total = 0
        for rows in self.src.batches("core_attachments", "attach_id", batch_size=self.batch_size):
            objs = []
            for row in rows:
                post_id = post_for.get(row["attach_id"])
                location = row.get("attach_location") or ""
                objs.append(
                    Attachment(
                        ipb_id=row["attach_id"],
                        post_id=post_id if post_id in post_ids else None,
                        uploader_id=users.get(row.get("attach_member_id")),
                        file=f"ipb/{location}" if location else "",
                        original_name=(row.get("attach_file") or location or "file")[:255],
                        size=row.get("attach_filesize") or 0,
                        is_image=bool(row.get("attach_is_image")),
                        uploaded_at=from_unix(row.get("attach_date")) or from_unix(1),
                        download_count=row.get("attach_hits") or 0,
                    )
                )
            self.upsert(
                Attachment, objs, ["ipb_id"],
                ["post", "uploader", "file", "original_name", "size", "is_image", "uploaded_at",
                 "download_count"],
            )
            total += len(objs)
        self.done("attachments", total)

    def referenced_files(self):
        """Paths (relative to IPB's uploads folder) that the imported data uses."""
        paths = self.forum_files_used()
        if "gallery" in self.addon_files:
            paths |= self.gallery_files()
        return paths

    def forum_files_used(self):
        """Paths in IPB's uploads folder used by the forum itself (and Pages), copied to media/ipb/."""
        paths = set()
        for name in Attachment.objects.exclude(file="").values_list("file", flat=True):
            paths.add(name)
        for name in User.objects.exclude(avatar="").values_list("avatar", flat=True):
            paths.add(name)
        for name in Forum.objects.exclude(icon="").values_list("icon", flat=True):
            paths.add(name)
        for name in Emoticon.objects.filter(ipb_id__isnull=False).values_list("image", flat=True):
            paths.add(name)
        # Images and emoticons embedded in post, PM, signature, About me and page HTML.
        media_re = re.compile(re.escape(media_prefix()) + r'([^"\'\s<>?#]+)')
        sources = [
            Post.objects.values_list("content", flat=True),
            Message.objects.values_list("content", flat=True),
            User.objects.exclude(signature="").values_list("signature", flat=True),
            User.objects.exclude(about_me="").values_list("about_me", flat=True),
        ]
        if "pages" in self.addon_files:
            sources.append(Page.objects.values_list("content", flat=True))
        for queryset in sources:
            for html in queryset.iterator(chunk_size=2000):
                paths.update("ipb/" + m for m in media_re.findall(html or ""))
        return {p[4:] for p in paths if p.startswith("ipb/")}

    @staticmethod
    def _strip_folder(names):
        """Imported paths are "<folder>/<path in IPB's folder>"; return the IPB paths."""
        return {n.split("/", 1)[1] for n in names if n and "/" in n}

    def gallery_files(self):
        """Paths in IPB's uploads folder of imported Gallery images and thumbnails."""
        names = set()
        for file, thumb in GalleryImage.objects.filter(ipb_id__isnull=False).values_list("file", "thumbnail"):
            names.update((file, thumb))
        return self._strip_folder(names)

    def import_files(self):
        """Copy only the files the site uses from IPB's uploads (and downloads) folders.

        Files of add-ons left out of --addon-files (including ones whose files
        stay in IPB's folder), and other apps' files in the same folders, are
        left behind. Files already copied are skipped, so re-runs are quick.
        Missing images show as placeholders.
        """
        if not self.uploads_dir:
            self.log("  no --uploads folder given, so no files were copied (placeholders will show)")
            return
        if not self.uploads_dir.is_dir():
            raise FileNotFoundError(f"Uploads folder not found: {self.uploads_dir}")
        self.log("  finding the files the site uses...")
        forum = self.forum_files_used() if self.forum_files else set()
        gallery = self.gallery_files() if "gallery" in self.addon_files else set()
        gallery_folder = Addon.folder_for(Addon.GALLERY)
        if gallery_folder == Addon.FORUM_FOLDER:
            forum, gallery = forum | gallery, set()
        if forum:
            self._copy_files(sorted(forum), [self.uploads_dir], Addon.FORUM_FOLDER, "IPB uploads")
        if gallery:
            self.log("  Gallery files:")
            self._copy_files(sorted(gallery), [self.uploads_dir], gallery_folder, "IPB uploads")
        if "downloads" not in self.addon_files:
            return
        wanted = sorted(self.referenced_download_files())
        if not wanted:
            return
        # IPB keeps Downloads files in their own folder; screenshots are often
        # in uploads, so look in both.
        roots = [d for d in (self.downloads_dir, self.uploads_dir) if d and d.is_dir()]
        if self.downloads_dir and not self.downloads_dir.is_dir():
            self.log(f"  downloads folder not found: {self.downloads_dir}; looking in uploads only")
        self.log("  Downloads files:")
        self._copy_files(wanted, roots, Addon.folder_for(Addon.DOWNLOADS), "IPB downloads")

    def _copy_files(self, wanted, roots, target_name, label):
        target = Path(settings.MEDIA_ROOT) / target_name
        copied = present = 0
        missing = []
        self.log(f"  {len(wanted)} files to check")
        for done, rel in enumerate(wanted, 1):
            if done % 1000 == 0:
                self.log(f"    {done}/{len(wanted)} checked, {copied} copied, {len(missing)} missing")
            src = None
            for root in roots:
                candidate = (root / rel).resolve()
                # Never follow paths outside the folder.
                if candidate.is_relative_to(root.resolve()) and candidate.is_file():
                    src = candidate
                    break
            if src is None:
                missing.append(rel)
                continue
            dest = target / rel
            if dest.is_file() and dest.stat().st_size == src.stat().st_size:
                present += 1
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
            copied += 1
        suffix = "" if target_name == "ipb" else f" ({target_name})"
        self.done(f"files copied{suffix}", copied)
        self.done(f"files already present{suffix}", present)
        self.done(f"files missing in {label}", len(missing))
        for rel in missing[:20]:
            self.log(f"    missing: {rel}")
        if len(missing) > 20:
            self.log(f"    ...and {len(missing) - 20} more")

    def referenced_download_files(self):
        """Paths (relative to IPB's downloads folder) of imported Downloads files and screenshots."""
        names = set()
        for upload, thumb in DownloadItem.objects.filter(ipb_id__isnull=False).values_list("upload", "thumbnail"):
            names.update((upload, thumb))
        return self._strip_folder(names)

    def import_gallery(self):
        """IPB Gallery: categories, permissions, albums, images and comments."""
        if not self.src.has_table("gallery_images"):
            self.log("  no gallery tables, skipping")
            return
        names = self.words()
        users = self.user_map()
        folder = Addon.folder_for(Addon.GALLERY)

        cats = []
        for row in self.src.query("SELECT * FROM {t:gallery_categories} ORDER BY category_id"):
            cid = row["category_id"]
            parent = row.get("category_parent_id")
            cats.append(GalleryCategory(
                id=cid, ipb_id=cid,
                name=(names.get(f"gallery_category_{cid}") or f"Category {cid}")[:255],
                description=rewrite_html(names.get(f"gallery_category_{cid}_desc", ""), self.old_urls),
                slug=(row.get("category_name_seo") or "")[:255] or "category",
                parent_id=parent or None,
                sort_order=row.get("category_position") or 0,
            ))
        self.upsert(GalleryCategory, cats, ["id"], ["ipb_id", "name", "description", "slug", "parent", "sort_order"])
        cat_ids = {c.id for c in cats}

        groups = dict(MemberGroup.objects.filter(ipb_id__isnull=False).values_list("ipb_id", "pk"))
        grants = defaultdict(dict)
        for row in self.src.query(
            "SELECT * FROM {t:core_permission_index} WHERE app = 'gallery' AND perm_type = 'category'"
        ):
            if row["perm_type_id"] not in cat_ids:
                continue
            # perm_2 is "view images"; fall back to "see category" when it's empty.
            columns = {"can_view": row.get("perm_2") or row.get("perm_view"),
                       "can_upload": row.get("perm_3"), "can_comment": row.get("perm_4")}
            for field, value in columns.items():
                value = (value or "").strip()
                for g in (groups.keys() if value == "*" else id_list(value)):
                    if g in groups:
                        grants[(row["perm_type_id"], groups[g])][field] = True
        CategoryPermission.objects.filter(category_id__in=cat_ids, group__ipb_id__isnull=False).delete()
        CategoryPermission.objects.bulk_create([
            CategoryPermission(category_id=c, group_id=g, can_view=f.get("can_view", False),
                               can_upload=f.get("can_upload", False), can_comment=f.get("can_comment", False))
            for (c, g), f in grants.items()
        ])

        albums = []
        for rows in self.src.batches("gallery_albums", "album_id", batch_size=self.batch_size):
            for row in rows:
                if row["album_category_id"] not in cat_ids:
                    continue
                albums.append(GalleryAlbum(
                    id=row["album_id"], ipb_id=row["album_id"], category_id=row["album_category_id"],
                    owner_id=users.get(row.get("album_owner_id")),
                    name=(row.get("album_name") or "")[:255] or "Album",
                    slug=(row.get("album_name_seo") or "")[:255] or "album",
                    description=rewrite_html(row.get("album_description") or "", self.old_urls),
                    # IPB album_type: 1 public, 2 private, 3 restricted to chosen members.
                    visibility=GalleryAlbum.PUBLIC if (row.get("album_type") or 1) == 1 else GalleryAlbum.PRIVATE,
                    created_at=from_unix(row.get("album_last_img_date")) or from_unix(1),
                ))
        self.upsert(GalleryAlbum, albums, ["id"],
                    ["ipb_id", "category", "owner", "name", "slug", "description", "visibility", "created_at"])
        album_ids = {a.id for a in albums}

        total = 0
        for rows in self.src.batches("gallery_images", "image_id", batch_size=self.batch_size):
            objs = []
            for row in rows:
                if row["image_category_id"] not in cat_ids:
                    continue
                original = row.get("image_original_file_name") or row.get("image_masked_file_name") or ""
                thumb = (row.get("image_small_file_name") or row.get("image_thumb_file_name")
                         or row.get("image_medium_file_name") or "")
                objs.append(GalleryImage(
                    id=row["image_id"], ipb_id=row["image_id"], category_id=row["image_category_id"],
                    album_id=row.get("image_album_id") if row.get("image_album_id") in album_ids else None,
                    uploader_id=users.get(row.get("image_member_id")),
                    title=(row.get("image_caption") or "")[:255] or "Image",
                    slug=(row.get("image_caption_seo") or "")[:255] or "image",
                    description=rewrite_html(row.get("image_description") or "", self.old_urls),
                    file=f"{folder}/{original}" if original else "",
                    thumbnail=f"{folder}/{thumb}" if thumb else "",
                    created_at=from_unix(row.get("image_date")) or from_unix(1),
                    view_count=row.get("image_views") or 0,
                    is_hidden=row.get("image_approved", 1) != 1,
                ))
            self.upsert(GalleryImage, objs, ["id"],
                        ["ipb_id", "category", "album", "uploader", "title", "slug", "description", "file",
                         "thumbnail", "created_at", "view_count", "is_hidden"])
            total += len(objs)
        GalleryImage.objects.filter(ipb_id__isnull=False, uploader__isnull=False, uploader_name="").update(
            uploader_name=Subquery(User.objects.filter(pk=OuterRef("uploader_id")).values("username")[:1])
        )

        image_ids = set(GalleryImage.objects.values_list("pk", flat=True))
        comments = 0
        if self.src.has_table("gallery_comments"):
            for rows in self.src.batches("gallery_comments", "comment_id", batch_size=self.batch_size):
                objs = [
                    GalleryComment(
                        ipb_id=row["comment_id"], image_id=row["comment_img_id"],
                        author_id=users.get(row.get("comment_author_id")),
                        author_name=(row.get("comment_author_name") or "")[:255],
                        content=rewrite_html(row.get("comment_text") or "", self.old_urls),
                        created_at=from_unix(row.get("comment_post_date")) or from_unix(1),
                        ip_address=clean_ip(row.get("comment_ip_address")),
                        is_hidden=row.get("comment_approved", 1) != 1,
                    )
                    for row in rows if row["comment_img_id"] in image_ids
                ]
                self.upsert(GalleryComment, objs, ["ipb_id"],
                            ["image", "author", "author_name", "content", "created_at", "ip_address", "is_hidden"])
                comments += len(objs)
        self.done("gallery categories", len(cats))
        self.done("gallery albums", len(albums))
        self.done("gallery images", total)
        self.done("gallery comments", comments)

    def import_downloads(self):
        """IPB Downloads: categories, permissions, files (with screenshots and links) and comments."""
        if not self.src.has_table("downloads_files"):
            self.log("  no downloads tables, skipping")
            return
        names = self.words()
        users = self.user_map()
        folder = Addon.folder_for(Addon.DOWNLOADS)

        cats = []
        for row in self.src.query("SELECT * FROM {t:downloads_categories} ORDER BY cid"):
            cid = row["cid"]
            cats.append(DownloadCategory(
                id=cid, ipb_id=cid,
                name=(names.get(f"downloads_category_{cid}") or f"Category {cid}")[:255],
                description=rewrite_html(names.get(f"downloads_category_{cid}_desc", ""), self.old_urls),
                slug=(row.get("cname_furl") or "")[:255] or "category",
                parent_id=row.get("cparent") or None,
                sort_order=row.get("cposition") or 0,
            ))
        self.upsert(DownloadCategory, cats, ["id"], ["ipb_id", "name", "description", "slug", "parent", "sort_order"])
        cat_ids = {c.id for c in cats}

        groups = dict(MemberGroup.objects.filter(ipb_id__isnull=False).values_list("ipb_id", "pk"))
        grants = defaultdict(dict)
        for row in self.src.query(
            "SELECT * FROM {t:core_permission_index} WHERE app = 'downloads' AND perm_type = 'category'"
        ):
            if row["perm_type_id"] not in cat_ids:
                continue
            # perm_2 is "view files"; fall back to "see category" when it's empty.
            columns = {"can_view": row.get("perm_2") or row.get("perm_view"), "can_submit": row.get("perm_3"),
                       "can_download": row.get("perm_4"), "can_comment": row.get("perm_5")}
            for field, value in columns.items():
                value = (value or "").strip()
                for g in (groups.keys() if value == "*" else id_list(value)):
                    if g in groups:
                        grants[(row["perm_type_id"], groups[g])][field] = True
        DownloadPermission.objects.filter(category_id__in=cat_ids, group__ipb_id__isnull=False).delete()
        DownloadPermission.objects.bulk_create([
            DownloadPermission(category_id=c, group_id=g, **{
                f: v.get(f, False) for f in ("can_view", "can_download", "can_submit", "can_comment")})
            for (c, g), v in grants.items()
        ])

        total = 0
        for rows in self.src.batches("downloads_files", "file_id", batch_size=self.batch_size):
            objs = []
            for row in rows:
                if row["file_cat"] not in cat_ids:
                    continue
                created = from_unix(row.get("file_submitted")) or from_unix(1)
                objs.append(DownloadFile(
                    id=row["file_id"], ipb_id=row["file_id"], category_id=row["file_cat"],
                    submitter_id=users.get(row.get("file_submitter")),
                    title=(row.get("file_name") or "")[:255] or "File",
                    slug=(row.get("file_name_furl") or "")[:255] or "file",
                    description=rewrite_html(row.get("file_desc") or "", self.old_urls),
                    version=(row.get("file_version") or "")[:50],
                    created_at=created,
                    updated_at=from_unix(row.get("file_updated")) or created,
                    download_count=row.get("file_downloads") or 0,
                    view_count=row.get("file_views") or 0,
                    # file_open: 1 approved, 0 awaiting approval, -1 hidden.
                    is_hidden=row.get("file_open", 1) == -1,
                    is_approved=row.get("file_open", 1) != 0,
                ))
            self.upsert(DownloadFile, objs, ["id"],
                        ["ipb_id", "category", "submitter", "title", "slug", "description", "version",
                         "created_at", "updated_at", "download_count", "view_count", "is_hidden",
                         "is_approved"])
            total += len(objs)
        DownloadFile.objects.filter(ipb_id__isnull=False, submitter__isnull=False, submitter_name="").update(
            submitter_name=Subquery(User.objects.filter(pk=OuterRef("submitter_id")).values("username")[:1])
        )
        file_ids = set(DownloadFile.objects.values_list("pk", flat=True))

        kinds = {"upload": DownloadItem.UPLOAD, "ssupload": DownloadItem.SCREENSHOT, "link": DownloadItem.LINK}
        items = 0
        for rows in self.src.batches("downloads_files_records", "record_id", batch_size=self.batch_size):
            objs = []
            for row in rows:
                kind = kinds.get(row.get("record_type"))
                # record_backup rows are older versions IPB keeps; only current files come across.
                if kind is None or row["record_file_id"] not in file_ids or row.get("record_backup"):
                    continue
                location = (row.get("record_location") or "").strip()
                thumb = (row.get("record_thumb") or "").strip()
                is_link = kind == DownloadItem.LINK
                if not location or (is_link and not location.startswith(("http://", "https://"))):
                    continue
                objs.append(DownloadItem(
                    ipb_id=row["record_id"], file_id=row["record_file_id"], kind=kind,
                    upload="" if is_link else f"{folder}/{location}",
                    thumbnail=f"{folder}/{thumb}" if thumb and not is_link else "",
                    url=location[:1000] if is_link else "",
                    name=(row.get("record_realname") or "")[:255],
                    size=row.get("record_size") or 0,
                    sort_order=0 if row.get("record_default") else 1,
                ))
            self.upsert(DownloadItem, objs, ["ipb_id"],
                        ["file", "kind", "upload", "thumbnail", "url", "name", "size", "sort_order"])
            items += len(objs)

        comments = 0
        if self.src.has_table("downloads_comments"):
            for rows in self.src.batches("downloads_comments", "comment_id", batch_size=self.batch_size):
                objs = [
                    DownloadComment(
                        ipb_id=row["comment_id"], file_id=row["comment_fid"],
                        author_id=users.get(row.get("comment_mid")),
                        author_name=(row.get("comment_author") or "")[:255],
                        content=rewrite_html(row.get("comment_text") or "", self.old_urls),
                        created_at=from_unix(row.get("comment_date")) or from_unix(1),
                        ip_address=clean_ip(row.get("comment_ip_address")),
                        is_hidden=row.get("comment_open", 1) != 1,
                    )
                    for row in rows if row["comment_fid"] in file_ids
                ]
                self.upsert(DownloadComment, objs, ["ipb_id"],
                            ["file", "author", "author_name", "content", "created_at", "ip_address", "is_hidden"])
                comments += len(objs)
        self.done("download categories", len(cats))
        self.done("download files", total)
        self.done("download files and screenshots", items)
        self.done("download comments", comments)

    def import_messages(self):
        users = self.user_map()
        convos = []
        for rows in self.src.batches("core_message_topics", "mt_id", batch_size=self.batch_size):
            for row in rows:
                if row.get("mt_is_deleted"):
                    continue
                created = from_unix(row.get("mt_date")) or from_unix(1)
                convos.append(
                    Conversation(
                        id=row["mt_id"],
                        ipb_id=row["mt_id"],
                        title=(row.get("mt_title") or "")[:255] or "(no subject)",
                        starter_id=users.get(row.get("mt_starter_id")),
                        created_at=created,
                        last_message_at=from_unix(row.get("mt_last_post_time")) or created,
                    )
                )
        self.upsert(
            Conversation, convos, ["id"],
            ["ipb_id", "title", "starter", "created_at", "last_message_at"],
        )
        convo_ids = {c.id for c in convos}

        participants = []
        for rows in self.src.batches(
            "core_message_topic_user_map", "map_id", batch_size=self.batch_size
        ):
            for row in rows:
                user_id = users.get(row["map_user_id"])
                if user_id and row["map_topic_id"] in convo_ids:
                    participants.append(
                        Participant(
                            conversation_id=row["map_topic_id"],
                            user_id=user_id,
                            last_read_at=from_unix(row.get("map_read_time")),
                            has_left=not row.get("map_user_active", 1),
                        )
                    )
        self.upsert(
            Participant, participants, ["conversation", "user"], ["last_read_at", "has_left"]
        )

        total = skipped = 0
        for rows in self.src.batches("core_message_posts", "msg_id", batch_size=self.batch_size):
            objs = [
                Message(
                    id=row["msg_id"],
                    ipb_id=row["msg_id"],
                    conversation_id=row["msg_topic_id"],
                    author_id=users.get(row.get("msg_author_id")),
                    content=rewrite_html(row.get("msg_post") or "", self.old_urls),
                    created_at=from_unix(row.get("msg_date")) or from_unix(1),
                    ip_address=clean_ip(row.get("msg_ip_address")),
                )
                for row in rows
                if row["msg_topic_id"] in convo_ids
            ]
            self.upsert(
                Message, objs, ["id"],
                ["ipb_id", "conversation", "author", "content", "created_at", "ip_address"],
            )
            total += len(objs)
            skipped += len(rows) - len(objs)
        if skipped:
            self.log(f"  skipped {skipped} messages in deleted or missing conversations")
        self.done("conversations", len(convos))
        self.done("conversation participants", len(participants))
        self.done("private messages", total)

    def import_pages(self):
        """Pages from IPB's Pages app (cms_pages), such as the welcome page."""
        if not self.src.has_table("cms_pages"):
            self.log("  no cms_pages table, skipping")
            return
        total = 0
        has_home = Page.objects.filter(is_home=True, ipb_id__isnull=True).exists()
        for row in self.src.query("SELECT * FROM {t:cms_pages} ORDER BY page_id"):
            # Page builder pages hold block tags rather than text; keep the HTML.
            content = CMS_TAG_RE.sub("", row.get("page_content") or "").strip()
            title = (row.get("page_title") or row.get("page_name") or "").strip()[:255]
            slug = slugify(row.get("page_seo_name") or title)[:100] or f"page-{row['page_id']}"
            if Page.objects.filter(slug=slug).exclude(ipb_id=row["page_id"]).exists():
                slug = f"{slug}-{row['page_id']}"[:100]
            page, created = Page.objects.get_or_create(
                ipb_id=row["page_id"], defaults={"title": title or slug, "slug": slug}
            )
            if created:
                page.content = rewrite_html(content, self.old_urls)
                page.is_home = bool(row.get("page_default")) and not has_home
                page.save()
            total += 1
        self.done("pages (new ones only; edits made here are kept)", total)

    def import_emoticons(self):
        """IPB's emoticons, for the chatbox's smiley picker."""
        if not self.src.has_table("core_emoticons"):
            self.log("  no core_emoticons table, skipping")
            return
        taken = set(Emoticon.objects.filter(ipb_id__isnull=True).values_list("code", flat=True))
        objs, seen = [], set()
        rows = self.src.query("SELECT * FROM {t:core_emoticons} ORDER BY emo_set_position, emo_position, id")
        for position, row in enumerate(rows):
            code = (row.get("typed") or "").strip()[:50]
            image = (row.get("image") or "").strip().lstrip("/")
            if not code or not image or code in seen or code in taken:
                continue
            seen.add(code)
            if "/" not in image:
                image = f"emoticons/{image}"
            objs.append(Emoticon(
                ipb_id=row["id"], code=code, image=f"ipb/{image}", position=position,
                in_picker=bool(row.get("clickable", 1)),
            ))
        self.upsert(Emoticon, objs, ["ipb_id"], ["code", "image", "position", "in_picker"])
        self.done("emoticons", len(objs))

    REACTION_EMOJI = (  # IPB reaction name or icon -> Noto Emoji code point
        (r"laugh|haha|funny|lol|rofl|joy", "1f602"), (r"thank", "1f64f"), (r"confus|huh", "1f615"),
        (r"sad|cry", "1f622"), (r"love|heart", "2764-fe0f"), (r"wow|surpris|shock|omg", "1f62e"),
        (r"angry|mad|rage", "1f620"), (r"salute", "1fae1"), (r"like|thumb|up", "1f44d"),
    )

    def import_reactions(self):
        """Reaction kinds, and members' reactions on posts.

        IPB's own reaction pictures aren't copied: each kind gets the Noto Emoji
        closest to its name, which can be changed in the admin.
        """
        kinds = self.import_reaction_kinds()
        if not self.src.has_table("core_reputation_index"):
            self.log("  no core_reputation_index table, skipping")
            return
        users = self.user_map()
        post_ids = set(Post.objects.values_list("pk", flat=True))
        like = Reaction.objects.filter(name__iexact="like").first() or Reaction.objects.first()
        dislike = Reaction.objects.filter(value__lt=0).order_by("position").first()
        added = 0
        where = "app = 'forums' AND type = 'pid'"
        for rows in self.src.batches("core_reputation_index", "id", where=where, batch_size=self.batch_size):
            objs = []
            for row in rows:
                user_id, post_id = users.get(row.get("member_id")), row.get("type_id")
                if not user_id or post_id not in post_ids:
                    continue
                if row.get("reaction") is not None:
                    reaction = kinds.get(row["reaction"])
                elif (row.get("rep_rating") or 0) > 0:
                    reaction = like  # IPB before 4.2: plain +1 reputation
                elif (row.get("rep_rating") or 0) < 0:
                    reaction = dislike  # ... or -1
                else:
                    reaction = None
                if reaction is None:
                    continue
                objs.append(PostReaction(
                    post_id=post_id, user_id=user_id, reaction=reaction,
                    created_at=from_unix(row.get("rep_date")) or timezone.now(),
                ))
            before = PostReaction.objects.count()
            PostReaction.objects.bulk_create(objs, ignore_conflicts=True, batch_size=self.batch_size)
            added += PostReaction.objects.count() - before
        self.done("reactions on posts", added)

    def import_reaction_kinds(self):
        """{IPB reaction id: Reaction}."""
        if not self.src.has_table("core_reactions"):
            return {}
        names = {}
        if self.src.has_table("core_sys_lang_words"):
            rows = self.src.query(
                "SELECT word_key, word_default, word_custom FROM {t:core_sys_lang_words} "
                "WHERE word_key LIKE 'reaction_title_%'"
            )
            for r in rows:
                names.setdefault(r["word_key"], r["word_custom"] or r["word_default"] or "")
        kinds = {}
        for row in self.src.query("SELECT * FROM {t:core_reactions}"):
            ipb_id = int(row["reaction_id"])
            icon = row.get("reaction_icon") or ""
            name = (names.get(f"reaction_title_{ipb_id}") or "").strip()
            if not name and re.search(r"like", icon, re.I):
                name = "Like"
            name = (name or f"Reaction {ipb_id}")[:50]
            label = f"{name} {icon}"
            emoji = next((e for pattern, e in self.REACTION_EMOJI if re.search(pattern, label, re.I)), "1f44d")
            reaction = (
                Reaction.objects.filter(ipb_id=ipb_id).first()
                or Reaction.objects.filter(ipb_id__isnull=True, name__iexact=name).first()
            )
            if reaction is None:
                if Reaction.objects.filter(name__iexact=name).exists():
                    name = f"{name} ({ipb_id})"[:50]
                reaction = Reaction(name=name, emoji=emoji, is_laugh=bool(motd.LAUGH_REACTION_RE.search(label)))
            reaction.ipb_id = ipb_id
            reaction.position = row.get("reaction_position") or ipb_id
            reaction.is_active = bool(row.get("reaction_enabled", 1))
            value = row.get("reaction_value")
            if value is not None:  # IPB's reputation value: +1, 0 or -1
                reaction.value = max(-1, min(1, int(value)))
            reaction.save()
            kinds[ipb_id] = reaction
        self.done("reaction kinds", len(kinds))
        return kinds

    MOTD_LIMIT = 200      # most quotes the motd step adds
    MOTD_MIN_LAUGHS = 2   # laughs a post needs to qualify

    def import_motd(self):
        """Message-of-the-day quotes from the posts members laughed at most.

        Uses laugh reactions (see the reactions step). Without any, it
        counts replies such as "lol" or "haha" towards the post they quote, or
        else the post just before them. Quotes already made are kept as edited;
        only their laugh count is updated.
        """
        laughs = self.motd_laughs_from_reactions()
        if not laughs:
            self.log("  no laugh reactions; counting replies like \"lol\" instead")
            laughs = self.motd_laughs_from_replies()
        existing = {q.post_id: q for q in MotdQuote.objects.filter(post_id__in=list(laughs))}
        posts = Post.objects.filter(pk__in=list(laughs), is_hidden=False, topic__is_hidden=False)
        posts = {p.pk: p for p in posts.only("pk", "content", "author_name")}
        added = updated = 0
        ranked = sorted(laughs.items(), key=lambda item: (-item[1], item[0]))
        for post_id, n in ranked:
            if n < self.MOTD_MIN_LAUGHS:
                break
            if post_id in existing:
                quote = existing[post_id]
                if quote.laughs != n:
                    quote.laughs = n
                    quote.save(update_fields=["laughs"])
                    updated += 1
                continue
            post = posts.get(post_id)
            if post is None or added >= self.MOTD_LIMIT:
                continue
            text = motd.excerpt(post.content, limit=None)
            if not 3 <= len(text) <= motd.MAX_LENGTH:
                continue  # empty (only images or quotes) or too long to read at a glance
            MotdQuote.objects.create(post=post, text=text, author_name=post.author_name, laughs=n)
            added += 1
        self.done("motd quotes added", added)
        if updated:
            self.done("motd quotes updated", updated)

    def motd_laughs_from_reactions(self):
        """{post id: laugh reactions} from reactions on the forum (imported or new)."""
        rows = (
            PostReaction.objects.filter(reaction__is_laugh=True)
            .values("post_id").annotate(n=Count("pk")).values_list("post_id", "n")
        )
        return dict(rows)

    def motd_laughs_from_replies(self):
        """{post id: replies laughing at it}, from short replies like "lol" or "haha"."""
        quote_re = re.compile(r'data-ipsquote-contentcommentid="(\d+)"')
        laughs = {}
        for reply in Post.objects.filter(is_first_post=False).only("pk", "topic_id", "created_at", "content").iterator():
            own_words = motd.excerpt(reply.content, limit=None)
            if len(own_words) > 120 or not motd.LAUGH_REPLY_RE.search(own_words):
                continue
            quoted = quote_re.search(reply.content)
            if quoted:
                target = int(quoted.group(1))
            else:
                target = (
                    Post.objects.filter(topic_id=reply.topic_id, created_at__lte=reply.created_at)
                    .exclude(pk=reply.pk).order_by("-created_at", "-pk").values_list("pk", flat=True).first()
                )
            if target:
                laughs[target] = laughs.get(target, 0) + 1
        return laughs

    def import_events(self):
        """Calendar events. Yearly repeats are kept; other repeats keep their first date only."""
        if not self.src.has_table("calendar_events"):
            self.log("  no calendar_events table, skipping")
            return
        users = self.user_map()
        objs, other_repeats = [], 0
        for row in self.src.query("SELECT * FROM {t:calendar_events} ORDER BY event_id"):
            if row.get("event_approved") is not None and int(row.get("event_approved") or 0) != 1:
                continue
            start = ipb_datetime(row.get("event_start_date"))
            if not start:
                continue
            rule = (row.get("event_recurring") or "").upper()
            yearly = "FREQ=YEARLY" in rule
            if rule and not yearly:
                other_repeats += 1
            objs.append(Event(
                ipb_id=row["event_id"],
                title=(row.get("event_title") or "Event").strip()[:255],
                description=rewrite_html(row.get("event_content") or "", self.old_urls),
                start=start,
                end=ipb_datetime(row.get("event_end_date")),
                all_day=bool(row.get("event_all_day")),
                repeats_yearly=yearly,
                author_id=users.get(row.get("event_member_id")),
                created_at=from_unix(row.get("event_saved")) or start,
            ))
        self.upsert(Event, objs, ["ipb_id"],
                    ["title", "description", "start", "end", "all_day", "repeats_yearly", "author"])
        self.done("events", len(objs))
        if other_repeats:
            self.log(f"  {other_repeats} events repeat weekly or monthly in IPB; only their first date was kept")

    def import_follows(self):
        """Members following topics, with how often they wanted emails.

        Follows set to "no notifications" in IPB are left out. Only replies
        posted after the import are emailed.
        """
        if not self.src.has_table("core_follow"):
            self.log("  no core_follow table, skipping")
            return
        users = self.user_map()
        topic_ids = set(Topic.objects.values_list("pk", flat=True))
        frequencies = dict(TopicSubscription.FREQUENCIES)
        now = timezone.now()
        objs, seen = [], set()
        rows = self.src.query(
            "SELECT follow_rel_id, follow_member_id, follow_added, follow_notify_freq "
            "FROM {t:core_follow} WHERE follow_app = 'forums' AND follow_area = 'topic'"
        )
        for row in rows:
            user_id, topic_id = users.get(row.get("follow_member_id")), row.get("follow_rel_id")
            frequency = (row.get("follow_notify_freq") or "").lower()
            if not user_id or topic_id not in topic_ids or frequency not in frequencies:
                continue
            if (user_id, topic_id) in seen:
                continue
            seen.add((user_id, topic_id))
            objs.append(TopicSubscription(
                user_id=user_id, topic_id=topic_id, frequency=frequency,
                created_at=from_unix(row.get("follow_added")) or now,
                last_sent_at=now, last_seen_at=now,
            ))
        self.upsert(TopicSubscription, objs, ["user", "topic"], ["frequency"])
        self.done("topic follows", len(objs))
        self.import_message_email_preferences()

    def import_ignored(self):
        """Members ignoring other members (IPB's core_ignored_users).

        IPB's choices carry over: posts (ignore_topics), signatures, private
        messages and @mentions. IPB had no chatbox setting, so the chatbox
        follows the posts choice. Staff can be listed but are never hidden.
        """
        if not self.src.has_table("core_ignored_users"):
            self.log("  no core_ignored_users table, skipping")
            return
        users = self.user_map()
        objs, seen = [], set()
        for row in self.src.query("SELECT * FROM {t:core_ignored_users}"):
            owner_id, ignored_id = users.get(row.get("ignore_owner_id")), users.get(row.get("ignore_ignore_id"))
            if not owner_id or not ignored_id or owner_id == ignored_id or (owner_id, ignored_id) in seen:
                continue
            kinds = {
                "posts": bool(row.get("ignore_topics")),
                "signatures": bool(row.get("ignore_signatures")),
                "messages": bool(row.get("ignore_messages")),
                "mentions": bool(row.get("ignore_mentions")),
            }
            kinds["chat"] = kinds["posts"]
            if not any(kinds.values()):
                continue
            seen.add((owner_id, ignored_id))
            objs.append(IgnoredMember(owner_id=owner_id, ignored_id=ignored_id, **kinds))
        self.upsert(IgnoredMember, objs, ["owner", "ignored"], list(IgnoredMember.KINDS))
        self.done("ignored members", len(objs))

    def import_reads(self):
        """IPB's read markers, so members' unread topics carry over.

        IPB keeps "marked the whole site read" on the member, and one marker
        per member and forum: when the forum was last marked read, plus the
        time each topic was read since. Anything older than the unread window
        counts as read anyway, so only newer markers are kept.
        """
        users = self.user_map()
        start = unread.window_start()
        site_reads = {}
        try:
            rows = self.src.query(
                "SELECT member_id, marked_site_read FROM {t:core_members} WHERE marked_site_read > ?",
                (int(start.timestamp()),),
            )
        except Exception:  # noqa: BLE001 - older IPB without the column
            self.src.rollback()
            rows = []
        for row in rows:
            user_id, read_at = users.get(row["member_id"]), from_unix(row["marked_site_read"])
            if user_id and read_at:
                site_reads[user_id] = read_at
        ForumRead.objects.filter(user_id__in=site_reads, forum__isnull=True).delete()
        ForumRead.objects.bulk_create(
            [ForumRead(user_id=u, forum=None, read_at=t) for u, t in site_reads.items()], batch_size=self.batch_size
        )
        self.done("site read markers", len(site_reads))

        if not self.src.has_table("core_item_markers"):
            self.log("  no core_item_markers table, skipping forum and topic markers")
            return
        forum_ids = set(Forum.objects.values_list("pk", flat=True))
        # Only topics active inside the window can still be unread.
        topic_forum = dict(Topic.objects.filter(last_post_at__gt=start).values_list("pk", "forum_id"))
        ipb_members = sorted(users)
        forum_objs, topic_reads = {}, {}
        for i in range(0, len(ipb_members), 200):
            chunk = ipb_members[i:i + 200]
            marks = ",".join("?" for _ in chunk)
            rows = self.src.query(
                "SELECT item_member_id, item_app_key_1, item_global_reset, item_read_array "
                f"FROM {{t:core_item_markers}} WHERE item_app = 'forums' AND item_member_id IN ({marks})",
                chunk,
            )
            for row in rows:
                user_id, forum_id = users[row["item_member_id"]], row.get("item_app_key_1")
                if forum_id not in forum_ids:
                    continue
                cutoff = max(start, site_reads.get(user_id, start))
                reset = from_unix(row.get("item_global_reset"))
                if reset and reset > cutoff:
                    key = (user_id, forum_id)
                    if key not in forum_objs or forum_objs[key] < reset:
                        forum_objs[key] = reset
                    cutoff = max(cutoff, reset)
                for topic_id, read_at in self.read_array(row.get("item_read_array")).items():
                    read_at = from_unix(read_at)
                    if topic_forum.get(topic_id) != forum_id or not read_at or read_at <= cutoff:
                        continue
                    key = (user_id, topic_id)
                    if key not in topic_reads or topic_reads[key] < read_at:
                        topic_reads[key] = read_at
        self.upsert(ForumRead, [ForumRead(user_id=u, forum_id=f, read_at=t) for (u, f), t in forum_objs.items()],
                    ["user", "forum"], ["read_at"])
        self.upsert(TopicRead, [TopicRead(user_id=u, topic_id=tp, read_at=t) for (u, tp), t in topic_reads.items()],
                    ["user", "topic"], ["read_at"])
        self.done("forum read markers", len(forum_objs))
        self.done("topic read markers", len(topic_reads))

    @staticmethod
    def read_array(value):
        """IPB 4 stores {topic id: unix time} as JSON; very old rows used PHP serialize."""
        if not value:
            return {}
        if isinstance(value, bytes):
            value = value.decode("utf-8", "replace")
        try:
            data = json.loads(value)
        except ValueError:
            data = dict(re.findall(r'i:(\d+);(?:i:|s:\d+:")(\d+)', value))
        if isinstance(data, list):
            data = dict(enumerate(data))
        if not isinstance(data, dict):
            return {}
        result = {}
        for key, stamp in data.items():
            try:
                result[int(key)] = int(stamp)
            except (TypeError, ValueError):
                continue
        return result

    def import_message_email_preferences(self):
        """Whether each member had IPB email them about new private messages.

        IPB keeps this as the "new_private_message" notification: a site default
        in core_notification_defaults, and each member's own choice in
        core_notification_preferences (a list such as "inline,email"). Members
        who had email turned off get "Never"; everyone else keeps what they have
        (new members start on "Immediately"). IPB had no digests for messages.
        """
        key = "new_private_message"
        if not self.src.has_table("core_notification_preferences"):
            self.log("  no core_notification_preferences table, message email settings skipped")
            return
        default_on = True
        if self.src.has_table("core_notification_defaults"):
            for row in self.src.query(
                "SELECT * FROM {t:core_notification_defaults} WHERE notification_key = ?", (key,)
            ):
                default_on = "email" in str(row.get("default") or "").split(",")
        users = self.user_map()
        off = set()
        rows = self.src.query(
            "SELECT member_id, preference FROM {t:core_notification_preferences} WHERE notification_key = ?",
            (key,),
        )
        chosen = {}
        for row in rows:
            user_id = users.get(row.get("member_id"))
            if user_id:
                chosen[user_id] = "email" in str(row.get("preference") or "").split(",")
        for user_id in users.values():
            if not chosen.get(user_id, default_on):
                off.add(user_id)
        User.objects.filter(pk__in=off).update(message_emails="off")
        self.done("members with message emails off", len(off))

    def import_moderation(self):
        """Forum moderators, warning reasons, warnings and current suspensions (see moderation.py)."""
        from .moderation import import_moderation

        import_moderation(self)

    def import_donations(self):
        """This year's donations from IPB's third-party "donate" app.

        Only the current calendar year is brought over, for the annual target.
        Each becomes a live payment keyed by its PayPal transaction ID, linked
        to the member unless it was anonymous. Amounts in USD count straight
        away; other currencies wait for ``manage.py donation_import_paypal``,
        which fills in PayPal's exact USD figures (and adds the subscription
        payments the donate app never recorded).
        """
        if not self.src.has_table("donate_users"):
            self.log("  no donate_users table (IPB donate app), skipping")
            return
        currencies = {}
        if self.src.has_table("donate_currency"):
            for row in self.src.query("SELECT * FROM {t:donate_currency}"):
                code = next((v for k, v in row.items() if isinstance(v, str) and re.fullmatch(r"[A-Z]{3}", v)), None)
                key = row.get("id", row.get("currency_id", row.get("c_id")))
                if code and key is not None:
                    currencies[int(key)] = code
        start = donation_history.year_start(timezone.localdate().year)
        users = self.user_map()
        rows = self.src.query(
            "SELECT * FROM {t:donate_users} WHERE status = 1 AND date >= ? ORDER BY date",
            (int(start.timestamp()),),
        )
        added = updated = other = 0
        for row in rows:
            txn = (row.get("txn_id") or "").strip()
            paid_at = from_unix(row.get("date"))
            amount = Decimal(str(row.get("amount") or 0))
            if not txn or not donation_history.IDENTIFIER.fullmatch(txn) or paid_at is None or amount <= 0:
                continue
            currency_id = int(row.get("currency") or 1)
            # The donate app's first currency is USD; anything unrecognised is treated as foreign.
            currency = currencies.get(currency_id) or ("USD" if currency_id == 1 else "other")
            user_id = None if row.get("anon") else users.get(row.get("member_id"))
            if currency == "USD":
                fee = Decimal(str(row.get("fees") or 0)).quantize(donation_history.CENT)
                gross, net = amount, amount - fee if 0 <= fee < amount else None
                fee = fee if net is not None else None
            else:
                # USD estimate at the donate app's rate; not counted towards
                # the target until the PayPal history import has PayPal's figures.
                other += 1
                rate = Decimal(str(row.get("rate") or 0)) or Decimal("1")
                gross, fee, net = (amount * rate).quantize(donation_history.CENT), None, None
            payment = Payment.objects.filter(paypal_id=txn).first()
            if payment is None:
                Payment.objects.create(
                    paypal_id=txn, environment=DonationSettings.LIVE, source=Payment.IPB, user_id=user_id,
                    campaign=donation_history.campaign_for(paid_at), gross_usd=gross, fee_usd=fee, net_usd=net,
                    status=Payment.COMPLETED, paid_at=paid_at,
                )
                added += 1
            elif payment.source == Payment.IPB:
                Payment.objects.filter(pk=payment.pk).update(user_id=user_id)
                updated += 1
            elif payment.user_id is None and user_id is not None:
                # Already imported from PayPal's history, which has no member.
                Payment.objects.filter(pk=payment.pk).update(user_id=user_id)
                updated += 1
        self.done("donations", added)
        if updated:
            self.log(f"  donations already imported, member links refreshed: {updated}")
        if other:
            self.log(f"  {other} not in USD: run manage.py donation_import_paypal to count them")

    def import_recount(self):
        """Recalculate the counters shown on forum and topic lists."""
        post_counts = dict(
            Post.objects.filter(is_hidden=False)
            .values("topic").annotate(n=Count("pk")).values_list("topic", "n")
        )
        topics = list(Topic.objects.only("pk", "reply_count", "forum_id", "is_hidden"))
        for topic in topics:
            topic.reply_count = max(post_counts.get(topic.pk, 0) - 1, 0)
        Topic.objects.bulk_update(topics, ["reply_count"], batch_size=self.batch_size)

        forum_stats = defaultdict(lambda: [0, 0])
        for topic in topics:
            if not topic.is_hidden:
                forum_stats[topic.forum_id][0] += 1
                forum_stats[topic.forum_id][1] += post_counts.get(topic.pk, 0)
        last_posts = (
            Post.objects.filter(is_hidden=False, topic__forum=OuterRef("pk"), topic__is_hidden=False)
            .order_by("-created_at", "-pk").values("pk")[:1]
        )
        forums = list(Forum.objects.annotate(latest=Subquery(last_posts)))
        for forum in forums:
            forum.topic_count, forum.post_count = forum_stats.get(forum.pk, (0, 0))
            forum.last_post_id = forum.latest
        Forum.objects.bulk_update(forums, ["topic_count", "post_count", "last_post"])
        self.done("recounted forums", len(forums))

    def reset_sequences(self):
        """Explicit ids were inserted, so move Postgres sequences past them."""
        sql = connection.ops.sequence_reset_sql(
            no_style(),
            [Forum, Topic, Post, Attachment, Conversation, Message, User, MemberGroup, Page,
             GalleryCategory, GalleryAlbum, GalleryImage, GalleryComment, DownloadCategory, DownloadFile],
        )
        if sql:
            with connection.cursor() as cursor:
                for statement in sql:
                    cursor.execute(statement)

    # Verification --------------------------------------------------------

    def verify(self):
        """Compare row counts in IPB with what was imported."""
        checks = [
            ("members", self.src.count("core_members"), User.objects.filter(ipb_id__isnull=False).count()),
            ("forums", self.src.count("forums_forums"), Forum.objects.filter(ipb_id__isnull=False).count()),
            ("topics", self.src.count("forums_topics", "state <> 'link' OR state IS NULL"),
             Topic.objects.filter(ipb_id__isnull=False).count()),
            ("posts", self.src.count("forums_posts"), Post.objects.filter(ipb_id__isnull=False).count()),
            ("conversations", self.src.count("core_message_topics", "mt_is_deleted = 0"),
             Conversation.objects.filter(ipb_id__isnull=False).count()),
            # Messages in deleted conversations, or whose conversation is gone,
            # can't be read in IPB either, so they aren't imported.
            ("private messages", self.src.query(
                "SELECT COUNT(*) AS n FROM {t:core_message_posts} p "
                "JOIN {t:core_message_topics} t ON t.mt_id = p.msg_topic_id "
                "WHERE t.mt_is_deleted = 0"
            )[0]["n"], Message.objects.filter(ipb_id__isnull=False).count()),
        ]
        return checks

