"""The "moderation" import step: IPB's forum moderators, warning reasons and warnings.

IPB 4 keeps these in:

- ``core_moderators``: ``id`` is a member id (``type`` 'm') or group id
  (``type`` 'g'); ``perms`` is ``*`` (everything) or JSON whose ``forums``
  key lists the forum ids they moderate (or -1 for all forums).
- ``core_members_warn_reasons``: ready-made reasons; their names are in the
  language table as ``core_warn_reason_<id>``.
- ``core_members_warn_logs``: each warning. Punishments (``wl_mq`` posts
  approved, ``wl_rpa`` posting restricted, ``wl_suspend``) are periods such as
  ``P3D``, or -1 for "until lifted".
- ``core_members.temp_ban``: a current suspension (unix time it ends, or -1
  for a permanent ban, which stays an inactive account).

Members whose global group already moderates everything need no rows. Every
part is skipped when its table isn't in the dump. Imported warnings count as
already read, so old ones don't pop up for members.
"""

import html
import json
import re
from datetime import timedelta

from django.utils import timezone
from django.utils.html import strip_tags

from apps.accounts.models import MemberGroup, User
from apps.forums.models import Forum, Post
from apps.moderation.models import INDEFINITE, ForumModerator, Warning, WarningReason

from .content import from_unix

IMPORTED_BAN = "Suspended on the old forum"

_PERIOD_RE = re.compile(
    r"^P(?:(?P<years>\d+)Y)?(?:(?P<months>\d+)M)?(?:(?P<weeks>\d+)W)?(?:(?P<days>\d+)D)?"
    r"(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?)?$"
)


def period_end(value, start):
    """When an IPB punishment that started at ``start`` ends, or None for no punishment."""
    if value in (None, "", 0, "0"):
        return None
    text = str(value).strip()
    if text == "-1":
        return start + INDEFINITE
    match = _PERIOD_RE.match(text.upper())
    if match:
        parts = {k: int(v) for k, v in match.groupdict().items() if v}
        days = parts.get("years", 0) * 365 + parts.get("months", 0) * 30 + parts.get("weeks", 0) * 7 + parts.get("days", 0)
        length = timedelta(days=days, hours=parts.get("hours", 0), minutes=parts.get("minutes", 0),
                           seconds=parts.get("seconds", 0))
        return start + length if length else None
    if text.isdigit():
        number = int(text)
        # A unix time it ends at, or (older rows) a number of hours.
        return from_unix(number) if number > 100_000_000 else start + timedelta(hours=number)
    return None


def plain(value):
    """IPB notes are editor HTML; the forum shows them as text."""
    text = re.sub(r"<br\s*/?>|</p>", "\n", value or "", flags=re.I)
    return html.unescape(strip_tags(text)).strip()


def forum_ids_in(perms, all_ids, top_ids):
    """(forum ids, include subforums) a core_moderators ``perms`` value covers."""
    if perms in (None, ""):
        return [], False
    if str(perms).strip() == "*":
        return top_ids, True
    try:
        data = json.loads(perms)
    except (TypeError, ValueError):
        return [], False
    if not isinstance(data, dict):
        return [], False
    forums = data.get("forums")
    if forums in (-1, "-1", "*", True):
        return top_ids, True
    if isinstance(forums, dict):
        forums = list(forums.values())
    if not isinstance(forums, list):
        return [], False
    ids = []
    for value in forums:
        try:
            ids.append(int(value))
        except (TypeError, ValueError):
            continue
    # IPB lists every forum the moderator was ticked for, subforums included.
    return [i for i in ids if i in all_ids], False


def can_warn(perms):
    if str(perms or "").strip() == "*":
        return True
    try:
        data = json.loads(perms)
    except (TypeError, ValueError):
        return True
    return not isinstance(data, dict) or data.get("mod_can_warn", True) not in (False, 0, "0")


def import_moderation(importer):
    import_forum_moderators(importer)
    reasons = import_warning_reasons(importer)
    import_warnings(importer, reasons)
    import_suspensions(importer)


def import_forum_moderators(importer):
    src = importer.src
    if not src.has_table("core_moderators"):
        importer.log("  no core_moderators table, skipping forum moderators")
        return
    users = importer.user_map()
    groups = dict(MemberGroup.objects.filter(ipb_id__isnull=False).values_list("ipb_id", "pk"))
    global_groups = set(MemberGroup.objects.filter(ipb_id__isnull=False)
                        .filter(is_moderator=True).values_list("ipb_id", flat=True)) | set(
        MemberGroup.objects.filter(ipb_id__isnull=False, is_admin=True).values_list("ipb_id", flat=True))
    all_ids = set(Forum.objects.values_list("pk", flat=True))
    top_ids = sorted(Forum.objects.filter(parent__isnull=True).values_list("pk", flat=True))
    ForumModerator.objects.filter(ipb_id__isnull=False).delete()
    objs, seen = [], set()
    for row in src.query("SELECT * FROM {t:core_moderators}"):
        kind, ipb_id = (row.get("type") or "").lower(), row.get("id")
        if kind == "g":
            if ipb_id in global_groups or ipb_id not in groups:
                continue
            target = {"group_id": groups[ipb_id]}
        elif kind == "m":
            if ipb_id not in users:
                continue
            target = {"user_id": users[ipb_id]}
        else:
            continue
        forum_ids, subforums = forum_ids_in(row.get("perms"), all_ids, top_ids)
        warn = can_warn(row.get("perms"))
        for forum_id in forum_ids:
            key = (forum_id, kind, ipb_id)
            if key in seen:
                continue
            seen.add(key)
            objs.append(ForumModerator(forum_id=forum_id, include_subforums=subforums, can_warn=warn,
                                       ipb_id=ipb_id, **target))
    # Moderators already made by hand for the same forum win.
    existing = set(ForumModerator.objects.values_list("forum_id", "user_id", "group_id"))
    objs = [o for o in objs if (o.forum_id, o.user_id, o.group_id) not in existing]
    ForumModerator.objects.bulk_create(objs, batch_size=importer.batch_size)
    importer.done("forum moderators", len(objs))


def reason_names(importer):
    src = importer.src
    if not src.has_table("core_sys_lang_words"):
        return {}
    rows = src.query("SELECT word_key, word_default, word_custom FROM {t:core_sys_lang_words} "
                     "WHERE word_key LIKE 'core_warn_reason_%'")
    names = {}
    for row in rows:
        suffix = row["word_key"].removeprefix("core_warn_reason_")
        if suffix.isdigit():
            names.setdefault(int(suffix), row["word_custom"] or row["word_default"] or "")
    return names


def import_warning_reasons(importer):
    """Returns {IPB reason id: (WarningReason id, name)}."""
    src = importer.src
    if not src.has_table("core_members_warn_reasons"):
        importer.log("  no core_members_warn_reasons table, skipping warning reasons")
        return {}
    names = reason_names(importer)
    objs = []
    for row in src.query("SELECT * FROM {t:core_members_warn_reasons}"):
        wr_id = row.get("wr_id")
        remove = int(row.get("wr_remove") or 0)
        unit = (row.get("wr_remove_unit") or "d").lower()
        expire = None
        if remove > 0:
            expire = max(1, -(-remove // 24)) if unit.startswith("h") else remove
        objs.append(WarningReason(
            ipb_id=wr_id, name=(names.get(wr_id) or f"Reason {wr_id}")[:100],
            points=max(int(row.get("wr_points") or 0), 0), points_expire_days=expire,
            position=int(row.get("wr_order") or 0),
        ))
    importer.upsert(WarningReason, objs, ["ipb_id"], ["name", "points", "points_expire_days", "position"])
    importer.done("warning reasons", len(objs))
    return {r.ipb_id: (r.pk, r.name) for r in WarningReason.objects.filter(ipb_id__isnull=False)}


def import_warnings(importer, reasons):
    src = importer.src
    if not src.has_table("core_members_warn_logs"):
        importer.log("  no core_members_warn_logs table, skipping warnings")
        return
    users = importer.user_map()
    names = dict(User.objects.filter(ipb_id__isnull=False).values_list("ipb_id", "username"))
    post_ids = set()
    rows = src.query("SELECT * FROM {t:core_members_warn_logs}")
    for row in rows:
        if (row.get("wl_content_app") or "") == "forums" and row.get("wl_content_id2"):
            post_ids.add(int(row["wl_content_id2"]))
    posts = set(Post.objects.filter(pk__in=post_ids).values_list("pk", flat=True))
    objs = []
    for row in rows:
        member = users.get(row.get("wl_member"))
        if member is None:
            continue
        created = from_unix(row.get("wl_date")) or timezone.now()
        reason = reasons.get(row.get("wl_reason"))
        expire = row.get("wl_expire_date")
        expires_at = from_unix(expire) if expire and int(expire) > 0 else None
        suspend_ends = [t for t in (period_end(row.get("wl_suspend"), created),
                                    period_end(row.get("wl_rpa"), created)) if t]
        post_id = row.get("wl_content_id2") if (row.get("wl_content_app") or "") == "forums" else None
        objs.append(Warning(
            ipb_id=row["wl_id"], member_id=member, moderator_id=users.get(row.get("wl_moderator")),
            moderator_name=names.get(row.get("wl_moderator"), "")[:150],
            reason_id=reason[0] if reason else None,
            reason_text=(reason[1] if reason else "Warning")[:255],
            points=max(int(row.get("wl_points") or 0), 0),
            note_member=plain(row.get("wl_note_member")), note_mods=plain(row.get("wl_note_mods")),
            post_id=int(post_id) if post_id and int(post_id) in posts else None,
            created_at=created, expires_at=expires_at,
            suspended_until=max(suspend_ends) if suspend_ends else None,
            moderate_until=period_end(row.get("wl_mq"), created),
            acknowledged_at=created,
        ))
    importer.upsert(Warning, objs, ["ipb_id"], [
        "member", "moderator", "moderator_name", "reason", "reason_text", "points", "note_member",
        "note_mods", "post", "created_at", "expires_at", "suspended_until", "moderate_until",
    ])
    importer.done("warnings", len(objs))


def import_suspensions(importer):
    """Members suspended until a date in IPB: active here, with a suspension until then."""
    now = timezone.now()
    users = importer.user_map()
    Warning.objects.filter(ipb_id__isnull=True, moderator__isnull=True, reason_text=IMPORTED_BAN,
                           member__ipb_id__isnull=False).delete()
    rows = importer.src.query(
        "SELECT member_id, temp_ban FROM {t:core_members} WHERE temp_ban > ?", (int(now.timestamp()),)
    )
    objs = []
    for row in rows:
        member = users.get(row["member_id"])
        until = from_unix(row["temp_ban"])
        if member is None or until is None:
            continue
        User.objects.filter(pk=member).update(is_active=True)
        objs.append(Warning(member_id=member, reason_text=IMPORTED_BAN, suspended_until=until,
                            created_at=now, acknowledged_at=now))
    Warning.objects.bulk_create(objs)
    importer.done("current suspensions", len(objs))
