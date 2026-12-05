"""A tiny IPB 4 database in SQLite, with the tables and columns the importer reads."""

import json
import sqlite3

from apps.importer.source import Source

SCHEMA = """
CREATE TABLE ibf_core_sys_lang (lang_id INTEGER, lang_default INTEGER);
CREATE TABLE ibf_core_sys_lang_words (lang_id INTEGER, word_key TEXT, word_default TEXT, word_custom TEXT);
CREATE TABLE ibf_core_sys_conf_settings (conf_key TEXT, conf_value TEXT, conf_default TEXT);
CREATE TABLE ibf_core_groups (g_id INTEGER, prefix TEXT, suffix TEXT, g_access_cp INTEGER,
    g_is_supmod INTEGER, g_use_pm INTEGER);
CREATE TABLE ibf_core_members (member_id INTEGER, name TEXT, email TEXT, members_pass_hash TEXT,
    members_pass_salt TEXT, joined INTEGER, last_visit INTEGER, last_activity INTEGER,
    member_group_id INTEGER, mgroup_others TEXT, member_title TEXT, signature TEXT,
    pp_main_photo TEXT, member_posts INTEGER, temp_ban INTEGER, bday_day INTEGER, bday_month INTEGER,
    bday_year INTEGER, marked_site_read INTEGER DEFAULT 0);
CREATE TABLE ibf_core_item_markers (item_key TEXT, item_member_id INTEGER, item_app TEXT,
    item_app_key_1 INTEGER, item_global_reset INTEGER, item_read_array TEXT);
CREATE TABLE ibf_core_pfields_data (pf_id INTEGER, pf_type TEXT);
CREATE TABLE ibf_core_pfields_content (member_id INTEGER, field_1 TEXT, field_2 TEXT);
CREATE TABLE ibf_forums_forums (id INTEGER, parent_id INTEGER, position INTEGER, name_seo TEXT, icon TEXT);
CREATE TABLE ibf_core_permission_index (app TEXT, perm_type TEXT, perm_type_id INTEGER,
    perm_view TEXT, perm_2 TEXT, perm_3 TEXT, perm_4 TEXT, perm_5 TEXT, perm_6 TEXT);
CREATE TABLE ibf_forums_topics (tid INTEGER, forum_id INTEGER, title TEXT, title_seo TEXT,
    starter_id INTEGER, starter_name TEXT, start_date INTEGER, last_post INTEGER, pinned INTEGER,
    state TEXT, approved INTEGER, views INTEGER, posts INTEGER, moved_to TEXT, poll_state INTEGER DEFAULT 0);
CREATE TABLE ibf_core_polls (pid INTEGER, start_date INTEGER, choices TEXT, starter_id INTEGER, votes INTEGER,
    poll_question TEXT, poll_only INTEGER, poll_view_voters INTEGER, poll_close_date INTEGER, poll_closed INTEGER);
CREATE TABLE ibf_core_voters (vid INTEGER, ip_address TEXT, vote_date INTEGER, member_id INTEGER,
    member_choices TEXT, poll INTEGER);
CREATE TABLE ibf_forums_posts (pid INTEGER, topic_id INTEGER, author_id INTEGER, author_name TEXT,
    post TEXT, post_date INTEGER, edit_time INTEGER, edit_name TEXT, ip_address TEXT,
    new_topic INTEGER, queued INTEGER, post_edit_reason TEXT);
CREATE TABLE ibf_core_edit_history (id INTEGER, class TEXT, content_id INTEGER, member INTEGER,
    time INTEGER, old TEXT, new TEXT, public INTEGER, reason TEXT);
CREATE TABLE ibf_core_attachments (attach_id INTEGER, attach_location TEXT, attach_file TEXT,
    attach_member_id INTEGER, attach_filesize INTEGER, attach_is_image INTEGER,
    attach_date INTEGER, attach_hits INTEGER);
CREATE TABLE ibf_core_attachments_map (attachment_id INTEGER, location_key TEXT, id1 INTEGER, id2 INTEGER);
CREATE TABLE ibf_core_message_topics (mt_id INTEGER, mt_title TEXT, mt_starter_id INTEGER,
    mt_date INTEGER, mt_last_post_time INTEGER, mt_is_deleted INTEGER);
CREATE TABLE ibf_core_message_topic_user_map (map_id INTEGER, map_user_id INTEGER,
    map_topic_id INTEGER, map_read_time INTEGER, map_user_active INTEGER);
CREATE TABLE ibf_cms_pages (page_id INTEGER, page_seo_name TEXT, page_title TEXT,
    page_content TEXT, page_default INTEGER);
CREATE TABLE ibf_gallery_categories (category_id INTEGER, category_parent_id INTEGER,
    category_name_seo TEXT, category_position INTEGER);
CREATE TABLE ibf_gallery_albums (album_id INTEGER, album_category_id INTEGER, album_owner_id INTEGER,
    album_name TEXT, album_name_seo TEXT, album_description TEXT, album_type INTEGER,
    album_last_img_date INTEGER);
CREATE TABLE ibf_gallery_images (image_id INTEGER, image_category_id INTEGER, image_album_id INTEGER,
    image_member_id INTEGER, image_caption TEXT, image_caption_seo TEXT, image_description TEXT,
    image_masked_file_name TEXT, image_original_file_name TEXT, image_small_file_name TEXT,
    image_thumb_file_name TEXT, image_medium_file_name TEXT, image_date INTEGER, image_views INTEGER,
    image_approved INTEGER);
CREATE TABLE ibf_gallery_comments (comment_id INTEGER, comment_img_id INTEGER, comment_author_id INTEGER,
    comment_author_name TEXT, comment_text TEXT, comment_post_date INTEGER, comment_approved INTEGER,
    comment_ip_address TEXT);
CREATE TABLE ibf_downloads_categories (cid INTEGER, cparent INTEGER, cposition INTEGER, cname_furl TEXT);
CREATE TABLE ibf_downloads_files (file_id INTEGER, file_cat INTEGER, file_name TEXT, file_name_furl TEXT,
    file_desc TEXT, file_submitter INTEGER, file_submitted INTEGER, file_updated INTEGER,
    file_downloads INTEGER, file_views INTEGER, file_version TEXT, file_open INTEGER);
CREATE TABLE ibf_downloads_files_records (record_id INTEGER, record_file_id INTEGER, record_type TEXT,
    record_location TEXT, record_realname TEXT, record_size INTEGER, record_thumb TEXT,
    record_backup INTEGER, record_default INTEGER);
CREATE TABLE ibf_downloads_comments (comment_id INTEGER, comment_fid INTEGER, comment_mid INTEGER,
    comment_author TEXT, comment_text TEXT, comment_date INTEGER, comment_open INTEGER,
    comment_ip_address TEXT);
CREATE TABLE ibf_core_emoticons (id INTEGER, typed TEXT, image TEXT, clickable INTEGER,
    emo_set TEXT, emo_position INTEGER, emo_set_position INTEGER);
CREATE TABLE ibf_calendar_events (event_id INTEGER, event_member_id INTEGER, event_title TEXT,
    event_content TEXT, event_start_date TEXT, event_end_date TEXT, event_all_day INTEGER,
    event_recurring TEXT, event_approved INTEGER, event_saved INTEGER);
CREATE TABLE ibf_core_reactions (reaction_id INTEGER, reaction_icon TEXT, reaction_enabled INTEGER,
    reaction_position INTEGER);
CREATE TABLE ibf_core_reputation_index (id INTEGER, member_id INTEGER, app TEXT, type TEXT,
    type_id INTEGER, reaction INTEGER, rep_date INTEGER, rep_rating INTEGER);
CREATE TABLE ibf_core_message_posts (msg_id INTEGER, msg_topic_id INTEGER, msg_author_id INTEGER,
    msg_post TEXT, msg_date INTEGER, msg_ip_address TEXT);
CREATE TABLE ibf_core_follow (follow_id TEXT, follow_app TEXT, follow_area TEXT, follow_rel_id INTEGER,
    follow_member_id INTEGER, follow_added INTEGER, follow_notify_freq TEXT);
CREATE TABLE ibf_core_notification_defaults (notification_key TEXT, "default" TEXT, disabled TEXT,
    editable TEXT);
CREATE TABLE ibf_core_notification_preferences (member_id INTEGER, notification_key TEXT, preference TEXT);
CREATE TABLE ibf_core_ignored_users (ignore_id INTEGER, ignore_owner_id INTEGER, ignore_ignore_id INTEGER,
    ignore_messages INTEGER, ignore_topics INTEGER, ignore_signatures INTEGER, ignore_mentions INTEGER);
CREATE TABLE ibf_core_moderators (id INTEGER, type TEXT, perms TEXT, updated INTEGER);
CREATE TABLE ibf_core_members_warn_reasons (wr_id INTEGER, wr_points INTEGER, wr_remove INTEGER,
    wr_remove_unit TEXT, wr_order INTEGER);
CREATE TABLE ibf_core_members_warn_logs (wl_id INTEGER, wl_member INTEGER, wl_moderator INTEGER,
    wl_date INTEGER, wl_reason INTEGER, wl_points INTEGER, wl_note_member TEXT, wl_note_mods TEXT,
    wl_mq TEXT, wl_rpa TEXT, wl_suspend TEXT, wl_acknowledged INTEGER, wl_content_app TEXT,
    wl_content_id1 INTEGER, wl_content_id2 INTEGER, wl_expire_date INTEGER);
"""

T = 1_600_000_000  # a fixed unix time


def insert(db, table, **row):
    columns = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    db.execute(f"INSERT INTO ibf_{table} ({columns}) VALUES ({marks})", tuple(row.values()))


def build(bcrypt_hash):
    db = sqlite3.connect(":memory:")
    db.executescript(SCHEMA)
    insert(db, "core_sys_lang", lang_id=1, lang_default=1)
    for key, text in {
        "core_group_2": "Guests", "core_group_3": "Members", "core_group_4": "Administrators",
        "core_group_6": "Moderators", "core_group_7": "VIP",
        "forums_forum_1": "General", "forums_forum_2": "Chit Chat",
        "forums_forum_2_desc": "<p>Talk about anything</p>", "forums_forum_3": "VIP Lounge",
        "gallery_category_1": "Screenshots", "gallery_category_2": "Staff pics",
        "downloads_category_1": "Mods", "downloads_category_1_desc": "<p>Game mods</p>",
        "downloads_category_2": "Staff tools",
        "core_pfield_1": "Location", "core_pfield_2": "About Me",
    }.items():
        insert(db, "core_sys_lang_words", lang_id=1, word_key=key, word_default=text, word_custom="")
    # A second language's words must be ignored.
    insert(db, "core_sys_lang_words", lang_id=2, word_key="core_group_3", word_default="Mitglieder", word_custom="")
    insert(db, "core_sys_conf_settings", conf_key="guest_group", conf_value="2", conf_default="2")

    for g_id, cp, supmod in [(2, 0, 0), (3, 0, 0), (4, 1, 1), (6, 0, 1), (7, 0, 0)]:
        insert(db, "core_groups", g_id=g_id, prefix="", suffix="", g_access_cp=cp, g_is_supmod=supmod, g_use_pm=1)

    members = [
        (1, "Ada", 4, "", bcrypt_hash, ""),
        (2, "Alice", 3, ",7,", "5f4dcc3b5aa765d61d8327deb882cf99", "s@lt"),
        (3, "Banned Bob", 3, "", "", ""),
    ]
    for member_id, name, group, others, pw_hash, salt in members:
        insert(db, "core_members", member_id=member_id, name=name, email=f"{member_id}@example.com",
               members_pass_hash=pw_hash, members_pass_salt=salt, joined=T, last_visit=T + 50,
               last_activity=T + 60, member_group_id=group, mgroup_others=others,
               member_title="", signature="<p>sig</p>", pp_main_photo="monthly_2020_01/av.png",
               member_posts=2, temp_ban=-1 if member_id == 3 else 0,
               bday_day=14 if member_id == 2 else 0, bday_month=7 if member_id == 2 else 0,
               bday_year=1970 if member_id == 2 else 0, marked_site_read=T + 10 if member_id == 3 else 0)

    insert(db, "core_pfields_data", pf_id=1, pf_type="Text")
    insert(db, "core_pfields_data", pf_id=2, pf_type="Editor")
    insert(db, "core_pfields_content", member_id=2, field_1="Leeds", field_2="<p>I fly Spitfires.</p>")
    insert(db, "core_pfields_content", member_id=3, field_1="", field_2=None)

    insert(db, "forums_forums", id=1, parent_id=-1, position=1, name_seo="general")
    insert(db, "forums_forums", id=2, parent_id=1, position=1, name_seo="chit-chat", icon="monthly_2021_03/chat-icon.png")
    insert(db, "forums_forums", id=3, parent_id=1, position=2, name_seo="vip-lounge")
    for fid, view in [(1, "*"), (2, "*"), (3, ",7,")]:
        insert(db, "core_permission_index", app="forums", perm_type="forum", perm_type_id=fid,
               perm_view=view, perm_2=view, perm_3=",3,4,6," if fid == 2 else ",7,",
               perm_4=",3,4,", perm_5="", perm_6="*")

    topics = [
        # tid, forum, title, state, approved, moved_to
        (10, 2, "Welcome", "open", 1, None),
        (11, 2, "Locked topic", "closed", 1, None),
        (12, 2, "Moved link", "link", 1, "20&3"),
        (13, 3, "VIP only", "open", 1, None),
        (14, 2, "Hidden topic", "open", -1, None),
    ]
    for tid, forum, title, state, approved, moved in topics:
        insert(db, "forums_topics", tid=tid, forum_id=forum, title=title, title_seo=title.lower().replace(" ", "-"),
               starter_id=1, starter_name="Ada", start_date=T, last_post=T + 100, pinned=1 if tid == 10 else 0,
               state=state, approved=approved, views=5, posts=1, moved_to=moved,
               poll_state={10: 1, 11: 2, 12: 3}.get(tid, 0))

    # Polls: 1 (IPB 4 JSON) on Welcome, 2 (old PHP serialize, closed) on the
    # locked topic, 3 on a moved-topic link (skipped).
    insert(db, "core_polls", pid=1, start_date=T, starter_id=1, votes=3, poll_question="Best plane?",
           poll_only=0, poll_view_voters=1, poll_close_date=-1, poll_closed=0, choices=json.dumps({
               "1": {"question": "Favourite fighter", "multi": 0, "choice": {"1": "Spitfire", "2": "Mustang"},
                     "votes": {"1": 2, "2": 1}},
               "2": {"question": "Which eras?", "multi": 1, "choice": {"1": "WW1", "2": "WW2", "3": "Jets"},
                     "votes": {"1": 1, "2": 2, "3": 0}},
           }))
    insert(db, "core_voters", vid=1, ip_address="", vote_date=T + 5, member_id=1, poll=1,
           member_choices=json.dumps({"1": [1], "2": [1, 2]}))
    insert(db, "core_voters", vid=2, ip_address="", vote_date=T + 6, member_id=2, poll=1,
           member_choices=json.dumps({"1": "2", "2": ["2"]}))
    # Member 99 wasn't imported: their vote stays in the totals only.
    insert(db, "core_voters", vid=3, ip_address="", vote_date=T + 7, member_id=99, poll=1,
           member_choices=json.dumps({"1": [1]}))
    insert(db, "core_polls", pid=2, start_date=T, starter_id=1, votes=0, poll_question="",
           poll_only=0, poll_view_voters=0, poll_close_date=T + 3600, poll_closed=1,
           choices='a:1:{i:1;a:3:{s:8:"question";s:6:"Again?";s:6:"choice";a:2:{i:1;s:3:"Yes";'
                   'i:2;s:2:"No";}s:5:"votes";a:2:{i:1;i:0;i:2;i:0;}}}')
    insert(db, "core_polls", pid=3, start_date=T, starter_id=1, votes=0, poll_question="Gone",
           poll_only=0, poll_view_voters=0, poll_close_date=0, poll_closed=0,
           choices=json.dumps({"1": {"question": "Q", "choice": {"1": "a", "2": "b"}}}))

    posts = [
        (100, 10, 1, "Ada", '<p>Hello <a href="<___base_url___>/topic/11-locked-topic/">see</a></p>'
                            '<p><img src="<___base_url___>/applications/core/interface/js/spacer.png" '
                            'data-src="<fileStore.core_Attachment>/monthly_2020_01/pic.jpg"></p>', 1, 0),
        (101, 10, 2, "Alice", '<a href="https://old.example.com/applications/core/interface/file/'
                              'attachment.php?id=500">file.zip</a> and https://old.example.com/forum/2-chit-chat/',
         0, 0),
        (102, 10, 0, "Guest", "<p>queued</p>", 0, 1),
        (103, 11, 1, "Ada", "<p>locked</p>", 1, 0),
        (104, 13, 2, "Alice", "<p>vip</p>", 1, 0),
        (105, 99, 2, "Alice", "<p>orphan</p>", 1, 0),
    ]
    for pid, tid, author, name, body, first, queued in posts:
        insert(db, "forums_posts", pid=pid, topic_id=tid, author_id=author, author_name=name, post=body,
               post_date=T + pid, edit_time=0, edit_name="", ip_address="10.0.0.1" if pid != 101 else "junk",
               new_topic=first, queued=queued)

    # Post 101 was edited twice in IPB. Edits of other content, of posts that
    # weren't imported, or with no earlier text, are skipped.
    db.execute("UPDATE ibf_forums_posts SET edit_time = ?, edit_name = 'Alice', post_edit_reason = 'typo' "
               "WHERE pid = 101", (T + 300,))
    post_class = "IPS\\forums\\Topic\\Post"
    edits = [
        (1, post_class, 101, 2, T + 200, "<p>first try</p>", "<p>second try</p>", ""),
        (2, post_class, 101, 2, T + 300, "<p>second try</p>", "<p>now</p>", "typo"),
        (3, post_class, 105, 2, T + 300, "<p>orphan before</p>", "<p>orphan</p>", ""),
        (4, post_class, 100, 1, T + 300, "", "<p>x</p>", ""),
        (5, "IPS\\core\\Statuses\\Status", 101, 2, T + 300, "<p>status</p>", "<p>s</p>", ""),
    ]
    for eid, cls, content_id, member, when, old, new, reason in edits:
        insert(db, "core_edit_history", **{"id": eid, "class": cls, "content_id": content_id, "member": member,
                                           "time": when, "old": old, "new": new, "public": 1, "reason": reason})

    insert(db, "core_attachments", attach_id=500, attach_location="monthly_2020_01/file.zip",
           attach_file="file.zip", attach_member_id=2, attach_filesize=1234, attach_is_image=0,
           attach_date=T, attach_hits=3)
    insert(db, "core_attachments_map", attachment_id=500, location_key="forums_Forums", id1=10, id2=101)

    insert(db, "core_message_topics", mt_id=7, mt_title="Hi Alice", mt_starter_id=1, mt_date=T,
           mt_last_post_time=T + 10, mt_is_deleted=0)
    insert(db, "core_message_topics", mt_id=8, mt_title="Deleted", mt_starter_id=1, mt_date=T,
           mt_last_post_time=T, mt_is_deleted=1)
    insert(db, "core_message_topic_user_map", map_id=1, map_user_id=1, map_topic_id=7, map_read_time=T + 10, map_user_active=1)
    insert(db, "core_message_topic_user_map", map_id=2, map_user_id=2, map_topic_id=7, map_read_time=0, map_user_active=1)
    insert(db, "core_message_posts", msg_id=70, msg_topic_id=7, msg_author_id=1, msg_post="<p>Hey</p>",
           msg_date=T + 10, msg_ip_address="10.0.0.2")
    # In a deleted conversation, and in one that no longer exists: both skipped.
    insert(db, "core_message_posts", msg_id=71, msg_topic_id=8, msg_author_id=1, msg_post="<p>Gone</p>",
           msg_date=T, msg_ip_address="")
    insert(db, "core_message_posts", msg_id=72, msg_topic_id=99, msg_author_id=1, msg_post="<p>Orphan</p>",
           msg_date=T, msg_ip_address="")
    insert(db, "gallery_categories", category_id=1, category_parent_id=0, category_name_seo="screenshots", category_position=1)
    insert(db, "gallery_categories", category_id=2, category_parent_id=0, category_name_seo="staff-pics", category_position=2)
    insert(db, "core_permission_index", app="gallery", perm_type="category", perm_type_id=1,
           perm_view="*", perm_2="*", perm_3=",3,", perm_4=",3,", perm_5="", perm_6="")
    insert(db, "core_permission_index", app="gallery", perm_type="category", perm_type_id=2,
           perm_view=",4,", perm_2=",4,", perm_3=",4,", perm_4=",4,", perm_5="", perm_6="")
    insert(db, "gallery_albums", album_id=5, album_category_id=1, album_owner_id=2, album_name="Alice's dogfights",
           album_name_seo="alices-dogfights", album_description="", album_type=1, album_last_img_date=T)
    insert(db, "gallery_albums", album_id=6, album_category_id=1, album_owner_id=2, album_name="Secret album",
           album_name_seo="secret-album", album_description="", album_type=2, album_last_img_date=T)
    for image_id, album, caption in [(40, 5, "Spitfire"), (41, 6, "Hidden one"), (42, 0, "Loose image")]:
        insert(db, "gallery_images", image_id=image_id, image_category_id=1, image_album_id=album,
               image_member_id=2, image_caption=caption, image_caption_seo=caption.lower().replace(" ", "-"),
               image_description="<p>desc</p>", image_masked_file_name=f"monthly_2020_01/large.{image_id}.jpg",
               image_original_file_name=f"monthly_2020_01/orig.{image_id}.jpg",
               image_small_file_name=f"monthly_2020_01/small.{image_id}.jpg", image_thumb_file_name="",
               image_medium_file_name="", image_date=T + image_id, image_views=7, image_approved=1)
    insert(db, "gallery_comments", comment_id=900, comment_img_id=40, comment_author_id=1, comment_author_name="Ada",
           comment_text="<p>Nice shot</p>", comment_post_date=T + 500, comment_approved=1, comment_ip_address="1.2.3.4")
    insert(db, "downloads_categories", cid=1, cparent=0, cposition=1, cname_furl="mods")
    insert(db, "downloads_categories", cid=2, cparent=0, cposition=2, cname_furl="staff-tools")
    insert(db, "core_permission_index", app="downloads", perm_type="category", perm_type_id=1,
           perm_view="*", perm_2="*", perm_3=",3,", perm_4=",3,4,", perm_5=",3,", perm_6="")
    insert(db, "core_permission_index", app="downloads", perm_type="category", perm_type_id=2,
           perm_view=",4,", perm_2=",4,", perm_3=",4,", perm_4=",4,", perm_5=",4,", perm_6="")
    insert(db, "downloads_files", file_id=30, file_cat=1, file_name="Skin pack", file_name_furl="skin-pack",
           file_desc="<p>Lots of skins</p>", file_submitter=2, file_submitted=T, file_updated=T + 100,
           file_downloads=12, file_views=40, file_version="1.2", file_open=1)
    insert(db, "downloads_files", file_id=31, file_cat=1, file_name="Pending", file_name_furl="pending",
           file_desc="", file_submitter=2, file_submitted=T, file_updated=T, file_downloads=0, file_views=0,
           file_version="", file_open=0)
    for rid, fid, kind, loc, real, backup in [
        (500, 30, "upload", "monthly_2020_02/skins.zip.abc", "skins.zip", 0),
        (501, 30, "upload", "monthly_2019_01/skins-old.zip.abc", "skins-old.zip", 1),
        (502, 30, "ssupload", "monthly_2020_02/shot.png", "shot.png", 0),
        (503, 30, "link", "https://mirror.example.com/skins.zip", "", 0),
        (504, 31, "upload", "monthly_2020_02/pending.zip", "pending.zip", 0),
    ]:
        insert(db, "downloads_files_records", record_id=rid, record_file_id=fid, record_type=kind,
               record_location=loc, record_realname=real, record_size=2048,
               record_thumb="monthly_2020_02/shot.thumb.png" if kind == "ssupload" else "",
               record_backup=backup, record_default=1)
    insert(db, "downloads_comments", comment_id=800, comment_fid=30, comment_mid=1, comment_author="Ada",
           comment_text="<p>Thanks!</p>", comment_date=T + 200, comment_open=1, comment_ip_address="1.2.3.4")
    insert(db, "cms_pages", page_id=1, page_seo_name="index.html", page_title="Welcome",
           page_content='{block="who_online"}<h2>Welcome to the Home!</h2><p>Since 2006.</p>', page_default=1)
    insert(db, "calendar_events", event_id=7, event_member_id=2, event_title="Game night",
           event_content="<p>Bring your kite</p>", event_start_date="2021-03-05 20:00:00",
           event_end_date="2021-03-05 23:00:00", event_all_day=0, event_recurring=None,
           event_approved=1, event_saved=T)
    insert(db, "calendar_events", event_id=8, event_member_id=1, event_title="Founding day",
           event_content="", event_start_date="2006-06-01 00:00:00", event_end_date=None,
           event_all_day=1, event_recurring="FREQ=YEARLY;INTERVAL=1", event_approved=1, event_saved=T)
    insert(db, "calendar_events", event_id=9, event_member_id=1, event_title="Not approved",
           event_content="", event_start_date="2021-01-01 00:00:00", event_end_date=None,
           event_all_day=1, event_recurring=None, event_approved=0, event_saved=T)
    insert(db, "core_emoticons", id=1, typed=":)", image="emoticons/smile.png", clickable=1,
           emo_set="default", emo_position=1, emo_set_position=1)
    insert(db, "core_emoticons", id=2, typed=":lol:", image="laugh.gif", clickable=0,
           emo_set="default", emo_position=2, emo_set_position=1)
    insert(db, "core_emoticons", id=3, typed=":)", image="emoticons/smile2.png", clickable=1,
           emo_set="other", emo_position=1, emo_set_position=2)
    # Reactions: 1 is "Like", 2 is "Haha" (named only in the language table), 3 a custom one.
    insert(db, "core_reactions", reaction_id=1, reaction_icon="reactions/react_like.png", reaction_enabled=1,
           reaction_position=1)
    insert(db, "core_reactions", reaction_id=2, reaction_icon="reactions/custom_2.png", reaction_enabled=1,
           reaction_position=2)
    insert(db, "core_reactions", reaction_id=3, reaction_icon="reactions/custom_3.png", reaction_enabled=0,
           reaction_position=3)
    insert(db, "core_sys_lang_words", lang_id=1, word_key="reaction_title_2", word_default="Haha", word_custom="")
    insert(db, "core_sys_lang_words", lang_id=1, word_key="reaction_title_3", word_default="Salute", word_custom="")
    # (member, post, reaction): 77 isn't a member, 999 isn't a post, and member 1's
    # second reaction on 101 is a duplicate the forum keeps only once.
    given = [(1, 101, 2), (3, 101, 2), (77, 101, 2), (1, 101, 1), (2, 100, 2), (3, 100, 1),
             (1, 104, 2), (3, 104, 2), (1, 999, 2)]
    for i, (member, pid, reaction) in enumerate(given, 1):
        insert(db, "core_reputation_index", id=i, member_id=member, app="forums", type="pid", type_id=pid,
               reaction=reaction, rep_date=T + i, rep_rating=1)
    # (app, area, topic, member, frequency): only forum topic follows that
    # still email someone are kept; 99 isn't a topic and 77 isn't a member.
    follows = [("forums", "topic", 10, 2, "immediate"), ("forums", "topic", 11, 2, "weekly"),
               ("forums", "topic", 10, 1, "daily"), ("forums", "topic", 10, 3, "none"),
               ("forums", "forum", 2, 1, "immediate"), ("core", "member", 2, 1, "immediate"),
               ("forums", "topic", 99, 1, "daily"), ("forums", "topic", 10, 77, "daily")]
    for i, (app, area, rel, member, freq) in enumerate(follows, 1):
        insert(db, "core_follow", follow_id=f"f{i}", follow_app=app, follow_area=area, follow_rel_id=rel,
               follow_member_id=member, follow_added=T + i, follow_notify_freq=freq)
    # Ignored members (owner, ignored, messages, topics, signatures, mentions):
    # 77 isn't a member, and a row that hides nothing is left out.
    ignores = [(2, 3, 1, 1, 0, 1), (3, 2, 0, 0, 1, 0), (2, 77, 1, 1, 1, 1), (1, 3, 0, 0, 0, 0)]
    for i, (owner, ignored, messages, topics, signatures, mentions) in enumerate(ignores, 1):
        insert(db, "core_ignored_users", ignore_id=i, ignore_owner_id=owner, ignore_ignore_id=ignored,
               ignore_messages=messages, ignore_topics=topics, ignore_signatures=signatures,
               ignore_mentions=mentions)
    # New private message emails: on by default; member 2 turned them off,
    # member 1 only turned off another notification, 77 isn't a member.
    insert(db, "core_notification_defaults", notification_key="new_private_message",
           **{'"default"': "inline,email"}, disabled="", editable="inline,email")
    for member, key, preference in [(2, "new_private_message", "inline"), (3, "new_private_message", "inline,email"),
                                    (1, "new_likes", ""), (77, "new_private_message", "")]:
        insert(db, "core_notification_preferences", member_id=member, notification_key=key, preference=preference)
    # Read markers: (member, app, forum, marked read at, {topic: read at}).
    # Member 2's row uses the old PHP-serialized format; 77 isn't a member.
    markers = [(1, "forums", 2, T + 20, '{"10": %d, "11": %d, "13": %d}' % (T + 500, T + 5, T + 500)),
               (2, "forums", 2, 0, "a:1:{i:10;i:%d;}" % (T + 300)),
               (1, "gallery", 1, T + 900, "{}"), (77, "forums", 2, T + 900, "{}")]
    for i, (member, app, key, reset, read) in enumerate(markers, 1):
        insert(db, "core_item_markers", item_key=f"k{i}", item_member_id=member, item_app=app,
               item_app_key_1=key, item_global_reset=reset, item_read_array=read)
    # Moderators: Alice moderates Chit Chat (and a forum that's gone); the VIP
    # group moderates everything; the Moderators group already moderates all.
    insert(db, "core_moderators", id=2, type="m", perms=json.dumps({"forums": [2, 99], "mod_can_warn": False}),
           updated=T)
    insert(db, "core_moderators", id=7, type="g", perms="*", updated=T)
    insert(db, "core_moderators", id=6, type="g", perms="*", updated=T)
    insert(db, "core_moderators", id=77, type="m", perms="*", updated=T)
    # Warnings: a reason named in the language table, and two warnings for Bob,
    # one over post 101 with a 3-day suspension and post checks for a week.
    insert(db, "core_sys_lang_words", lang_id=1, word_key="core_warn_reason_1", word_default="Spamming",
           word_custom="")
    insert(db, "core_members_warn_reasons", wr_id=1, wr_points=3, wr_remove=48, wr_remove_unit="h", wr_order=1)
    insert(db, "core_members_warn_logs", wl_id=1, wl_member=3, wl_moderator=1, wl_date=T, wl_reason=1,
           wl_points=3, wl_note_member="<p>Stop &amp; think</p>", wl_note_mods="<p>bot?</p>", wl_mq="P7D",
           wl_rpa=None, wl_suspend="P3D", wl_acknowledged=0, wl_content_app="forums", wl_content_id1=10,
           wl_content_id2=101, wl_expire_date=T + 86400)
    insert(db, "core_members_warn_logs", wl_id=2, wl_member=3, wl_moderator=1, wl_date=T + 10, wl_reason=0,
           wl_points=1, wl_note_member="", wl_note_mods="", wl_mq=None, wl_rpa=None, wl_suspend="-1",
           wl_acknowledged=1, wl_content_app="", wl_content_id1=0, wl_content_id2=0, wl_expire_date=-1)
    insert(db, "core_members_warn_logs", wl_id=3, wl_member=77, wl_moderator=1, wl_date=T, wl_reason=1,
           wl_points=1, wl_note_member="", wl_note_mods="", wl_mq=None, wl_rpa=None, wl_suspend=None,
           wl_acknowledged=1, wl_content_app="", wl_content_id1=0, wl_content_id2=0, wl_expire_date=-1)
    db.commit()
    return Source(db, prefix="ibf_", placeholder="?")
