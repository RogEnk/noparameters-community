# Importing from IPB

Djangora can take over from an Invision Power Board (IPB) 4 forum. The
importer reads a MySQL dump of the IPB database and IPB's `uploads` folder,
and brings across members (who keep their passwords), content, files and old
links. Skip this page if you're starting a new forum.

## What comes across

| From IPB | In Djangora |
| --- | --- |
| Member groups | Groups with their names, admin and moderator flags |
| Members | Accounts with passwords, primary and secondary groups, titles, signatures, avatars, bans (a suspension until a date becomes a suspension here, see Moderation), birthdays and the IPB About Me profile field when present |
| Forums and categories | The same tree, with each group's forum permissions |
| Topics and posts | Pinned, locked and hidden states, quotes, attachments, embedded images and emoticons |
| Post edits | The "Edited" note with its reason, and earlier versions from IPB's edit log (only kept when IPB's "Log edits" setting was on, and IPB may have pruned old entries) |
| Polls | Each topic's poll with its questions, choices and votes (votes by members who weren't imported still count in the totals) |
| Private messages | Conversations and their participants |
| Reactions | Reactions on posts and their reputation values (old "+1" reputation becomes Like, "-1" a negative reaction such as Dislike) |
| Topic follows | Follows with each member's email frequency, and who turned off new message emails |
| Ignored members | Who ignores whom, and whether their posts, signatures, messages and mentions were hidden (the chatbox follows the posts choice) |
| Read markers | Which topics each member has read, so their unread content carries over (only markers inside the unread window) |
| Moderation | Forum moderators (members and groups, per forum), warning reasons, warnings with their points, suspensions and post checks, and current suspensions (`temp_ban`). Imported warnings count as already read |
| Calendar | Events and members' birthdays |
| Emoticons | The chatbox smiley set (swap them for Noto Emoji afterwards if you like) |
| Pages add-on | Page content, used for the welcome page |
| Gallery add-on | Categories, permissions, albums, images and comments |
| Downloads add-on | Categories, permissions, files, screenshots, links and comments, and files still waiting for approval |

Clubs are not imported. Moved-topic placeholders and deleted PM conversations
are skipped. At the end the importer prints IPB's row counts next to what it
imported, so you can check nothing went missing.

The message of the day is filled from the imported reactions: the `motd` step
picks the posts members laughed at most.

## Passwords

IPB 4 password hashes come across as `ipb_bcrypt$<hash>`, and older IPB 3
hashes as `ipb_md5$<salt>$<hash>`. Members sign in with their existing
passwords, and Django upgrades each hash to its own format on their first
sign-in. IPB admins become Django superusers.

If you create your own superuser before importing, give it **the same name as
your IPB account**: the importer links the two and keeps the password you set.

## Old links keep working

Forums, topics, posts, members, PM conversations, gallery images and
downloads keep their IPB ids, so old addresses land on the same content:

- `/topic/123-title/`, `/topic/123-title/page/2/` and `/forum/5-name/`
- `?do=findComment&comment=456` links to single posts
- `/profile/42-name/` member profiles
- `/gallery/image/...` and `/files/file/...`
- old attachment links, through `/ipb/attachment/<id>/` (which checks the
  reader's permissions)

Links inside posts that point at the old forum's address are rewritten to the
new one (`--old-url`, or `OLD_URLS` on the server).

## Only the files that are used

IPB's `uploads` folder usually holds years of files nobody links to any more.
The `files` step copies only what the forum uses: attachments, avatars,
images and emoticons embedded in posts, and the files of the add-ons you
import. Files IPB itself had lost are listed, and show as placeholder images.
`manage.py ipb_file_lists --used` / `--unused` lists both sets so you can
archive the rest.

The Gallery and Downloads can also leave their files in IPB's folder and have
the web server serve them from there. See
[Optional sections](admin-guide.md#optional-sections).

## Re-running is safe

Every step updates existing rows by their IPB id and adds new ones, so you can
rehearse the move as often as you like and run it one last time on the day.
Members' passwords and admin rights are only set the first time a member is
imported, so changes made on the new site aren't overwritten. Files already
copied are skipped.

The steps, in order:

```
groups members forums topics posts edits polls attachments messages pages
gallery downloads emoticons events reactions motd follows ignored reads donations files recount
```

Run any of them on their own, for example only `reactions` or `files`.

## Trying an import on your own computer

1. Put the IPB MySQL dump in `ipb-dump/` (as `.sql` or `.sql.gz`) and a copy
   of IPB's `uploads` folder in `ipb-uploads/`. If IPB has the Downloads
   add-on, put a copy of its `downloads` folder (in the forum root) in
   `ipb-downloads/`. These folders are git-ignored. Create `ipb-uploads/`
   even if it's empty, or podman will refuse to start.

2. Start the stack with the `import` profile. MariaDB loads the dump on its
   first start, which can take a few minutes for a large dump:

   ```sh
   podman compose --profile import up --build
   ```

3. In a second terminal, run the import:

   ```sh
   podman compose exec web python manage.py import_ipb --uploads /ipb-uploads --downloads /ipb-downloads --old-url https://your-old-forum.example.com
   ```

   | Option | What it does |
   | --- | --- |
   | `--prefix ibf_` | IPB's table prefix, if it has one (check with `SHOW TABLES`) |
   | `--old-url URL` | An address the old forum used; give it once per address |
   | `--only posts recount` | Run only these steps |
   | `--addons gallery` | Import only these add-ons; `--addons` on its own skips them all |
   | `--addon-files gallery pages` | Copy files only for these add-ons (handy for leaving large Downloads files behind) |

   Without `--uploads`, missing images show as placeholders, which is fine
   for a first look without copying the uploads folder.

To load a different dump, remove the import database volume
(`podman volume rm forums_ipbdata`) and start again.

## Moving a live forum

On a server, `scripts/import.sh` does the same job and starts and stops the
import database for you. [Installing on a server](DEPLOY.md#importing-from-ipb)
walks through the whole move:

1. **Rehearse** on a test address such as `new.example.com` while IPB stays
   live, and check members, posts, images, messages and old links.
2. **Cutover day:** put IPB in offline mode, take a fresh dump, re-run the
   import (only what changed is copied), point the forum's address at
   Djangora, and take a backup. Rolling back is a matter of removing the web
   server lines and turning IPB's offline mode off.

The Gallery, Downloads and Pages can also be imported later, from the admin
(**Optional sections**), while the forum is running.
