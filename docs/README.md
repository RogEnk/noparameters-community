# Djangora documentation

Djangora is a self-hosted community forum built with Django. It has
everything a busy community needs in one place: boards and topics, private
messages, a realtime chatbox, reactions, a gallery, a downloads section, a
calendar and five themes. It can also bring over a whole Invision Power Board
(IPB) 4 forum, with members' passwords, posts, messages and old links intact.

![The forum's front page: chatbox, recent images, forums and sidebar](images/forum-index.png)

The screenshots show *Skyline Flyers*, a made-up community filled with
sample data by `python manage.py demo_data` (see
[Getting started](getting-started.md)). Every name and picture in them is
invented.

## Pages

| Page | What it covers |
| --- | --- |
| [Feature tour](features.md) | What members, moderators and admins can do, with screenshots |
| [Getting started](getting-started.md) | Try it on your own computer, with or without sample data |
| [Installing on a server](DEPLOY.md) | Production setup with podman and Apache, updates, backups, email, spam protection |
| [Importing from IPB](importing-from-ipb.md) | Moving an Invision Power Board 4 forum over |
| [Admin guide](admin-guide.md) | Every setting in the admin and in `.env` |

## At a glance

- **Forums:** categories, sub-forums, pinned/locked/hidden topics, a rich-text
  editor with drag-and-drop pictures and files, quote and multi-quote, polls,
  signatures, @mentions, unread markers, search with filters, and moderation tools
  including merge, split and move.
- **Notification bell** with a history of mentions, quotes, reactions, replies
  and messages, and a **report queue** where moderators handle reported
  posts, messages and chat lines.
- **Members page** to browse, search, filter and sort members.
- **RSS feeds** of new topics (whole forum and per forum) and a **sitemap**
  for search engines, both limited to what guests may read.
- **Member groups and permissions:** per-forum, per-group rights to view,
  read, post, reply, upload and download, and the same idea for the gallery
  and downloads.
- **Private messages:** conversations with one or more members, with a live
  pop-up, email alerts (immediately, daily or weekly digest, or never), name
  suggestions, and inbox tools to mark read or unread and delete.
- **Realtime chatbox** at the top of the front page, with smileys and YouTube
  links that play in place.
- **Reactions** on posts, with a live pop-up when someone reacts to yours and
  a catch-up pop-up for the ones you missed.
- **Ranks and reputation:** post-count rank themes, reaction-based reputation
  and optional per-forum reputation.
- **Following topics** by email: immediately, or as a daily or weekly digest.
- **Gallery** with albums, comments and a full-screen viewer.
- **Downloads** with versions, screenshots, an approval queue and
  permission-checked downloads (Apache mod_xsendfile or nginx X-Accel-Redirect
  for large files).
- **Calendar** with events and members' birthdays.
- **Message of the day:** a funny quote from the forum, picked from the posts
  members laughed at most.
- **Quote and joke of the day:** a daily quote and dad joke in the sidebar,
  optionally posted to a forum or topic each morning. Comes with its own
  collection, and you can add your own.
- **Five themes** (Classic, Warbird, Barnstormer, Cold War, Flight Ops) that
  members pick for themselves; the admin follows the member's theme.
- **Site pages:** an admin-editable welcome page, banner, favicon and
  sidebar blocks.
- **Browser setup wizard** for a new site: settings tested and saved, first
  admin created, then the wizard switches itself off. **Passkey** sign-in and
  editable site settings in the admin.
- **Experimental sandbox donations:** PayPal test checkout, annual targets and
  restricted administration. No live payments are supported; see
  [donation administration](admin-guide.md#donation-administration).
- **Spam protection** on sign-up: email confirmation, StopForumSpam,
  throwaway-address blocking and bot traps.
- **IPB 4 importer** that can be re-run safely and keeps old links working.

## Built with

Django 5.2, Django Channels with Daphne (chatbox and pop-ups), PostgreSQL,
Redis, and podman for the containers. Apache (or nginx) sits in front and
handles HTTPS. Without Postgres and Redis it runs on SQLite with an in-memory
chat layer, which is handy for development.
