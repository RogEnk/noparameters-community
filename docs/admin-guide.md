# Admin guide

Everything about running a Djangora site is in the admin at `/forums/admin/`
(or `/admin/` when the forum is at the site root). Members with *Staff
status* ticked on their account can sign in to it (imported IPB admins get it
automatically), and superusers can change everything. It follows the signed-in
member's theme; there's a theme picker in its header too.

![The admin, Classic theme](images/admin-optional-sections.png)

Many site settings can be changed in the admin; server and deployment
settings live in `.env`. See [Site settings](#site-settings) and
[Settings in .env](#settings-in-env).

- [Member groups and permissions](#member-groups-and-permissions)
- [Members](#members)
- [Forums](#forums)
- [Reactions and topic follows](#reactions-and-topic-follows)
- [Polls, reports and notifications](#polls-reports-and-notifications)
- [Chat](#chat)
- [Site settings](#site-settings)
- [Site pages](#site-pages)
- [Calendar](#calendar)
- [Gallery](#gallery)
- [Downloads](#downloads)
- [Optional sections](#optional-sections)
- [Download delivery](#download-delivery)
- [Donation administration](#donation-administration)
- [Going live with PayPal donations](#going-live-with-paypal-donations)
- [Importing earlier donations](#importing-earlier-donations)
- [Settings in .env](#settings-in-env)

## Donation administration

Donations start in PayPal's sandbox, with test money. Once checkout, webhooks
and refunds have been tested there, switch to live (see
[Going live](#going-live-with-paypal-donations)).

The donation settings panel is separate from ordinary site administration.
Only named active staff accounts authorized by a trusted server operator can
open it, and changing settings requires a recent passkey verification. Staff
or superuser status alone does not grant access. Server operators and
unrestricted application administrators can ultimately control the system;
this protection does not secure the PayPal account or the rest of the admin.
After verification, **Annual targets** lets an authorized administrator add
a USD target for each year or update its amount. Progress excludes payments
whose net USD value or any adjustment is unknown.

To authorize an account, the server operator runs
`python manage.py donation_enroll USERNAME` in the application environment
and gives its one-time code to that person through a secure channel. It
expires after 15 minutes. Do not save it in tickets or logs. The person signs
in, opens **Donation settings** in the admin header, enters the code and
registers a passkey. Verify the passkey before opening the settings panel.
Use HTTPS, except for local development at `http://localhost`.
The code is consumed when registration starts; if the device prompt is
cancelled or registration fails, request a new code from the operator.

On Windows, follow the Windows Hello prompt; on a Mac, use Touch ID or the
device password; on iPhone or iPad, use Face ID, Touch ID or the device
passcode; on Android, use the device screen lock. A compatible security key
may also be used. Follow the browser and device prompts, and use only a
trusted device. After verification, an administrator can register an
additional passkey without another enrollment code.

If all passkeys are lost or compromised, ask the server operator to run
`python manage.py donation_enroll USERNAME --revoke-passkeys` and securely
deliver the new enrollment code. This revokes all existing donation
passkeys for that account and invalidates its prior donation-panel sessions.
It does not revoke the site's normal login sessions or PayPal access.
To remove donation administration access entirely, the operator runs
`python manage.py donation_revoke USERNAME`; this also removes the account's
donation passkeys and invalidates prior donation-panel sessions. Enrollment,
revocation, successful passkey verification and settings or target changes
are logged at INFO without the codes or secrets. Ensure INFO logging is
enabled, and protect and retain logs according to the site's policy.

The PayPal client secret is encrypted at rest using a separate server key.
Before saving it, the server operator must create a protected `data/secrets`
directory and run `python manage.py donation_create_key` once in the
application environment. For container deployments, the directory is
mounted into the web container. Production uses a host directory; create it
with restrictive permissions first. Local Podman uses the `donation_secrets`
named volume because a Windows bind mount may not enforce Linux file
permissions. Back up `data/secrets/donations.key` securely **separately**
from database backups and restore it to the same location with owner-only
permissions. Losing the key makes the stored secret unrecoverable; replacing
it does not decrypt existing secrets. Never commit the key or include it in
container images. Restrict key, database and server access to trusted
operators.

For the local Podman volume, `podman cp WEB_CONTAINER:/app/data/secrets/donations.key
SECURE_BACKUP_PATH` copies the key out; substitute the web container name
and a protected backup location. To recover, stop application writes and
copy the matching original key back into the same path in the web container,
then set its permissions to `600` inside the container before restarting.
Never replace a key with a newly generated one to recover old ciphertext.

![Registering or verifying a donation passkey](images/donation-access.png)

Enabled donation administrators can use **Donation admin** in the site
header to verify their passkey. The administration buttons link to settings,
annual targets, and subscriptions; each page still requires recent verification.
If verification expires, the panel returns to the passkey page. Unsaved changes
must be re-entered after verification.

![The donation settings panel (made-up sample ids)](images/donation-settings.png)

The settings panel can test whether the saved credentials authenticate with
PayPal, in whichever environment (sandbox or live) is selected. This test
does not check checkout, subscriptions or webhook delivery.

### Going live with PayPal donations

Live credentials, webhooks and monthly plans are separate from sandbox ones:
PayPal's live and sandbox environments share nothing. Sandbox payments stay
in the ledger, marked as sandbox, and never count towards live progress or
live supporter badges.

1. **Prepare the PayPal account.** Check that the business account is
   verified, can receive USD, and allows donations and subscriptions. Turn on
   two-step login. In the [developer dashboard](https://developer.paypal.com/dashboard/)
   switch to **Live**, open **Apps & Credentials** and create (or open) a REST
   app. Under the app's features, tick **Transaction search** if you want to
   import earlier donations (see below).
2. **Register the live webhook** in that live app: the site's public HTTPS
   address plus `/donations/webhook/` (or `/forums/donations/webhook/` with the
   `forums` prefix), with the same events as in the sandbox (see below). Copy
   its webhook ID (not an event ID).
3. **Monthly donations (optional).** In the live account, create a product
   and a plan exactly as described for the sandbox below, and copy its plan ID.
4. **Before switching**, cancel any sandbox test subscriptions, run
   `./scripts/webhook-status.sh`, and check PayPal's sandbox webhook log. Open
   sandbox webhook issues are closed when you switch, because they only
   concerned test money.
5. **Switch.** In **Donation settings**, choose **Live**, enter the live
   client ID, secret and webhook ID, the live plan ID (or leave it blank),
   untick **Donations checkout enabled**, and save. The form refuses to switch
   with sandbox IDs or with checkout on. Press **Test connection**.
6. **Turn checkout on** and save. The donation page, the forum index sidebar
   and badges now use live payments only, and the target progress is shown to
   everyone. Unfinished sandbox donations can no longer be completed.
7. **Test with real money**: give a small one-time donation and check it
   shows on the donation page, in **Annual targets**, and in PayPal's live
   webhook event log. Refund it from PayPal if you like and check that
   progress goes down. Start a small monthly donation, check the first
   payment, and cancel it from your PayPal account when done.

Once a live donation has been made, the site can't go back to the sandbox,
and the live PayPal account can't be swapped for another. To stop taking
donations, untick **Donations checkout enabled**: webhooks keep working, so
existing subscriptions and refunds are still recorded. Turning checkout off
does not cancel subscriptions; donors (or you, in PayPal) cancel those.

### Importing earlier donations

Donations made before the switch, for example through the old forum
software, can be brought into the ledger so this year's target shows the
whole year:

- The IPB import's `donations` step brings over this calendar year's
  donations from IPB's third-party "donate" app, linked to the members who
  gave them (anonymous ones stay unlinked). USD donations count straight
  away; other currencies wait for PayPal's figures.
- `manage.py donation_import_paypal` reads the live PayPal account's
  transaction history (needs **Transaction search** ticked on the app, which
  can take a few hours to take effect). It finds one-time and subscription
  payments, refunds and reversals, with PayPal's own fees, from 1 January this
  year by default (`--since`, `--until`, `--days N`). Payments in another
  currency count once PayPal converted them to USD. It only shows what it
  found until you add `--apply`, never stores payer names or emails, and
  never links a payment to a member by email. Running it again doesn't count
  anything twice, and payments the donations page already recorded are left
  alone.

PayPal keeps three years of history and returns new transactions up to three
hours late. Subscriptions set up outside this forum (for example through the
old forum) keep paying into the PayPal account but send nothing the forum
recognises, so run the PayPal import daily to count them:

```
15 4 * * * cd /home/USER/forums && ./scripts/paypal-donations.sh --apply >> data/donations-import.log 2>&1
```

`./scripts/paypal-donations.sh` runs the import on the server (the last 7 days
unless you give `--since`); add `--list` to see each payment.

### Sandbox checkout and subscriptions

A named donation administrator can enter the sandbox REST client ID and
secret, webhook ID, and optionally a monthly plan ID. The secret is
write-only. Test the connection, then enable **Donations checkout enabled**;
it is off by default. Create
an annual USD target in **Annual targets**. Sandbox transactions and
supporter badges are clearly labelled; do not treat them as real donations.
While sandbox checkout is enabled, active staff can preview all annual targets
on the sandbox donation page and the current year's target in the forum index
sidebar. These previews are hidden from other visitors and count only sandbox
payments; in live mode, progress counts only live payments and everyone sees
it. If financial review is required, progress is withheld.

![Annual targets](images/donation-targets.png)

Enter only each ID itself, without a label. The webhook registration ID is
different from the event IDs shown in PayPal's webhook event log.

In the PayPal developer sandbox, create a webhook pointing to the site's
public HTTPS donation webhook URL: `/donations/webhook/` at the site root,
or `/forums/donations/webhook/` when the forum uses the `forums` prefix.
Subscribe to order approval, capture completed/refunded/reversed,
subscription lifecycle, sale completed/refunded/reversed and dispute
events. Local webhook testing requires an HTTPS tunnel to the local web
server. Configure the site's allowed hosts and proxy securely for that
public hostname; never expose the administrative panel without HTTPS.

Webhook failure logs distinguish OAuth from the verification API and may include
allowlisted PayPal error codes and top-level field names. They do not include
credentials, signatures, or raw event or error bodies.
On the production container host, run `./scripts/webhook-status.sh` to see
unresolved financial reviews and matching failure logs from the current web
container in the last 24 hours. Logs may be lost when the container is replaced,
and not every rejected request produces a failure log. PayPal delivery status
must still be checked in the PayPal Developer webhook events dashboard.

For monthly donations, create an active PayPal sandbox plan with one
indefinite regular monthly USD cycle, fixed pricing, no trial, no setup fee
and no additional tax. Enter its plan ID and optional comma-separated
suggested amounts. Donors may enter a different amount; PayPal must accept
the subscription-level price override. The review page shows the exact
monthly sandbox charge before approval. Fee coverage is optional, defaults
off and is an estimate, not a guarantee of net proceeds.

The passkey-protected **Subscriptions** page can reconcile a known
subscription's PayPal history in inclusive ranges of up to 31 days. Use a
smaller range if PayPal reports additional pages. Completed payments count
only when PayPal provides a verified USD net. Capture refunds count only
when PayPal identifies the original capture and reports the USD account debit;
unknown refunds and disputes are excluded. Unprocessed financial
webhooks temporarily hide progress and badges and appear under **Annual
targets**; a successful PayPal retry clears the event warning. Unsupported
events require developer investigation rather than assuming success.
Members opt in to the supporter badge in **Edit profile**; anonymous
donations are not linked to an account.

## Member groups and permissions

**Accounts > Member groups.** Every member has a primary group and any
number of secondary groups, and gets the rights of all of them.

![Editing a member group](images/admin-member-group.png)

| Setting | What it does |
| --- | --- |
| Name prefix / suffix | HTML around the member's name, such as a colour |
| Is guest group | Used for visitors who aren't signed in (one group) |
| Is default | New sign-ups join this group (one group) |
| Is moderator | Moderate topics and posts in every forum, chat, gallery and downloads (for only some forums, see [Forum moderators](#forum-moderators)) |
| Is admin | Everything on the site (the admin also needs *Staff status* on the account) |
| Can use messages | Send and receive private messages |
| Can use chat | Post in the chatbox |
| Can post events | Add events to the calendar |
| Can refresh MOTD | See the ↻ button on the message of the day |
| Can see the member list | Open the [Members page](features.md#members-page) (admins always can) |

What a group may do in each forum is set on the forum (see below). The
Gallery and Downloads have their own per-category permissions.

## Members

**Accounts > Users.** Search and edit members: their groups, titles,
signatures and avatars, *Staff status* and *Superuser status*, or untick
*Active* to stop someone signing in. Members imported from
IPB keep their IPB id.

**Requests to delete someone's details.** Deleting a member here (or with
the *Delete selected users* action) does the same as members deleting their
own account: it also clears their name and IP address from their posts,
messages, comments, uploads, notifications and reports, which then show
"Former member". It doesn't delete what they wrote or uploaded; delete any of
that separately if they ask. Backups keep the old data until they expire
(14 days by default). The hourly job (`scripts/send-digests.sh`) also clears
every IP address older than 90 days (`python manage.py prune_ip_addresses
--days N` for another period).

## Forums

**Forums > Forums.** Create categories (tick *Is category*) and the forums
inside them, set their order, description and icon. The **Forum permissions**
table at the bottom has a row per member group:

![A forum's permissions](images/admin-forum.png)

| Column | Allows |
| --- | --- |
| Can view | Seeing the forum in lists |
| Can read | Opening and reading its topics |
| Can start topics | Starting new topics |
| Can reply | Replying |
| Can upload | Adding pictures and files to posts |
| Can download | Downloading files attached to posts |

A group with no row has no access, so a staff-only forum simply has rows for
the staff groups only. The guest group's rows also decide what goes in the
RSS feeds and the sitemap for search engines: only forums guests can read
are listed there (see [RSS feeds and sitemap](features.md#rss-feeds-and-sitemap)). **Topics**, **Posts** and **Attachments** can also be
searched and edited here, though moderators usually work from the forum
itself.

## Reactions and topic follows

**Forums > Reactions.** Rename, reorder or switch off reaction kinds, and
choose each one's picture by its Noto Emoji code point (the files are in
`apps/chat/emoticons/noto/`). *Is laugh* marks the kinds that count towards
the message of the day. Switching a kind off hides it from the picker but
keeps past reactions. *Value* is what the kind adds to the post author's
reputation: positive (+1), neutral (0) or negative (-1).

**Forums > Forums** has two reputation switches per forum, also editable
straight from the list. *Allow negative reactions* offers negative kinds such
as Dislike there (they're hidden everywhere else). *Reputation counts only
here* gives the forum its own reputation bar, built only from reactions in it;
when it's off, reactions there count towards members' site-wide reputation.

![Rank themes in the admin](images/admin-rank-themes.png)

**Accounts > Rank themes.** Sets of ranks members earn by post count:
Military, Peasant to Monarch, Aviation Career, Ages of Life, Corporate Ladder and
Gamer. Tick *In use* on the one the site should show. Open a theme to edit its
ranks: title (gender neutral), optional female and male titles used for
members who set their gender, posts needed, and an icon, which is a military insignia, a Noto
Emoji code point (as for reactions) or your own upload. Add a theme of your own
the same way. To give one member a rank regardless of posts, pick it under
*Rank* on their account (from any theme); leave it empty to go back to ranking
by posts.

**Accounts > Reputation levels.** The steps on the reputation bar. Positive
points are the green levels, negative points the red ones (for example -15).
The highest level shows the gold crown and the lowest the blood-red bar. The
bar has one segment per level on the longer side, less the top one.

**Forums > Topic subscriptions** lists who follows what, and how often they're
emailed.

## Forum moderators

**Moderation > Forum moderators.** Pick a forum and either a member or a
group. They moderate that forum, and the forums inside it unless *Include
subforums* is unticked; *Can warn* lets them warn members over posts there.
Groups with *Is moderator* or *Is admin* already moderate every forum and
need no rows here.

![Forum moderators](images/admin-forum-moderators.png)

## Warnings and new-member approval

**Moderation > Warning reasons** are the ready-made reasons on the warning
form: points, how many days the points count, and any suspension or post
checks. Four common ones come with a new forum; change them freely.
**Moderation > Warnings** lists every warning, where one can be corrected.
Moderators work warnings from members' posts and profiles (see
[Warnings and suspensions](features.md#warnings-and-suspensions)).

New-member approval is off until *Approve new members' first posts* in the
Site settings (Moderation) is set to a number, such as 3. Members with fewer
approved posts than that have their posts held for a moderator. Imported
members keep their IPB post counts, so only genuinely new members wait.
Editing a post that was already approved doesn't hold it again.

## Polls, reports and notifications

**Polls > Polls** and **Questions** list every poll, where they can be
corrected or deleted; members' votes are kept with them. Day to day, topic
starters and moderators manage polls from the topic.

**Reports > Reports** holds every report with its history. Moderators work
them from the **Reports** link in the site header instead (see
[Reporting content](features.md#reporting-content)); who counts as a
moderator comes from *Is moderator* and *Is admin* on member groups. Forum
moderators see only reports of posts in their forums.

The notification bell needs no setup. The hourly digest job
(`scripts/send-digests.sh`) deletes read notifications after 90 days and
unread ones after a year, along with unread markers older than the unread
window.

## Chat

**Chat > Chat messages:** the chatbox history, where messages can be removed.
**Chat > Emoticons:** the smiley set, with the code members type (such as
`:)` or `:lol:`), the picture, the order and whether it's in the picker.
`manage.py swap_emoticons` swaps IPB's stock smileys for the bundled Noto
Emoji, and `--add-missing` adds a standard set to a new forum (see
[DEPLOY.md](DEPLOY.md#swapping-ipbs-smileys-for-noto-emoji)).

## Site settings

**Site pages > Site settings** lets administrators change the site name,
logo, footer credit, time zone and site address; sender address, topic and
message email and digest settings; the unread window (how many days back
posts can count as unread, 30 by default); new-member post approval; sign-up spam checks; post
attachments (largest file, allowed file types and the longest side of
photos); and IPB table prefix and old addresses. An environment variable set to a non-empty value takes
precedence over the admin value and locks that field. Remove the environment
setting and restart the application to make it editable. Server connections,
secrets and other deployment options still need server-side configuration.

![Site settings](images/admin-site-settings.png)

## Site pages

| Admin page | What it's for |
| --- | --- |
| **Pages** | Pages written in a rich-text editor. Tick *Is home* on one to make it the welcome page at the site root, and *Show in nav* to link a page from the header. |
| **Banners** | The picture across the top of every page. Only one is active at a time; with none, the header shows `SITE_LOGO` or the site name. |
| **Favicons** | The browser-tab icon (`.ico`, `.png` or `.svg`). Only one is active at a time; with none, a plain built-in icon is used. |
| **Sidebar blocks** | Boxes in the front page's right-hand column. Kinds: *Your own HTML* (widgets, iframes), *Birthdays today*, *Birthdays this month*, *Upcoming events*, *Message of the day*, *Quote of the day* and *Joke of the day*. Each has a position, an optional height, and can be limited to some member groups. |
| **Messages of the day** | The quotes the message of the day picks from. Edit the text, untick *Is active* to skip one, or delete it. |
| **Quotes and jokes** (Quote and joke of the day) | The list the daily quote and joke come from. *Import from text* adds your own, one per line; the buttons above the list add back the bundled collection or copy the jokes at icanhazdadjoke.com. |
| **Daily posts** (Quote and joke of the day) | Post the quote or joke of the day as a new topic in a forum, or as a reply in one topic, at a set hour. The *Post today's now* action posts straight away. |

"Your own HTML" is shown exactly as written, so only paste code you trust.

## Calendar

**Calendar > Events.** Events have a start, an optional end, can be all-day,
and can repeat every year. Members of groups with *Can post events* add them
from the calendar itself.

## Gallery

**Gallery > Categories, Albums, Images, Comments.** Each category has a row
per member group: *can view*, *can upload* and *can comment*. Images and
comments can be hidden or deleted here or by moderators on the site.

## Downloads

**Downloads > Categories.** Each category has a row per member group: *can
view*, *can download*, *can upload* and *can comment*, plus **New files need
approval**. The category list has bulk actions:

- **Set a group's permissions on the selected categories**, for example
  "Members can view and download everything", including subcategories.
- **New files need a moderator's approval** / **New files are shown straight
  away**.

**Downloads > Files** has an **Approve the selected files** action for files waiting in the
queue; moderators can also approve or reject from the site.
See [Downloads](DEPLOY.md#downloads) in the server guide for details.

## Optional sections

**Optional sections > Optional sections** turns the Gallery and Downloads on
or off and decides how they're imported from IPB.

| Setting | What it does |
| --- | --- |
| Installed | Off: the section's pages return "not found" and it leaves the menus, the front page and the admin. Nothing is deleted. |
| Import from IPB | Whether the IPB import brings the section over. |
| IPB files | *Copy them to a new folder* (only the files the forum uses), or *Leave them in IPB's existing folder* and serve them from there. |
| Folder name / IPB folder on the server | Where the files live. The page then shows the exact Apache lines to add. |

**Pages** (IPB's Pages add-on, for the welcome page) is listed with only the
import switch. To import, tick sections in the list, choose **Import the
selected sections from IPB now** and press Go; follow the progress under
**Optional sections > IPB imports**. The full procedure is in
[DEPLOY.md](DEPLOY.md#optional-sections-gallery-and-downloads).

## Download delivery

On the **Downloads** optional section, **Download delivery** chooses how a
permitted download reaches the member:

![Download delivery and Check now](images/admin-downloads-delivery.png)

| Choice | Good for |
| --- | --- |
| The forum sends them (default) | Nothing to install; fine for small files |
| Apache sends them with mod_xsendfile | Fast, resumable large downloads |
| nginx sends them with X-Accel-Redirect | The same, when nginx is in front |
| Link straight to the file | No setup, but no protection |

The page shows the web server lines for the choice, including the rule that
stops direct access to the files. **Check now** asks the web server to send a
test file (and one imported IPB file) the chosen way and reports whether it
worked and whether downloads can resume, so you can switch over safely.
Step by step: [Keeping files behind the download permission](DEPLOY.md#keeping-files-behind-the-download-permission).

## Settings in .env

Server-wide settings are read from `.env` next to `compose.prod.yaml` (see
`.env.prod.example`). Many of the options below can alternatively be changed
in [Site settings](#site-settings) when not set in the environment. After
changing `.env`, run `./scripts/update.sh`. If the
forum was set up with the [setup wizard](DEPLOY.md#setting-up-in-the-browser),
the values it chose are in `data/config/settings.env`; anything in `.env` wins
over them.

| Setting | What it does |
| --- | --- |
| `SITE_NAME` | The site's name, shown when there's no banner or logo |
| `SITE_LOGO` | A header logo under `data/media/`, used when there's no banner |
| `ATTACHMENT_MAX_MB`, `ATTACHMENT_FILE_TYPES`, `ATTACHMENT_IMAGE_MAX_PX` | Pictures and files in posts: largest file (20), allowed extensions, longest side of photos in pixels (2000; 0 keeps them as they are) |
| `SHOW_POWERED_BY` | `false` hides the "Powered by Djangora" credit and Docs link in the footer (shown by default) |
| `APP_VERSION` | The version in that credit and next to the admin header. Normally left unset: `scripts/update.sh` reads it from the latest git tag |
| `URL_PREFIX` | The path the forum lives under (`forums`), or empty for the site root |
| `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` | The site's addresses |
| `TIME_ZONE` | Times shown on the site and when digests go out |
| `EMAIL_URL`, `DEFAULT_FROM_EMAIL`, `MAIL_HOST` | Outgoing mail for sign-ups, password resets, topic and message emails |
| `SITE_URL` | The address used in links inside emails |
| `TOPIC_EMAILS` | Topic and private message emails: `all`, `staff` (only staff are emailed, for testing) or `off` |
| `DIGEST_HOUR`, `DIGEST_WEEKDAY` | When daily and weekly digests are sent |
| `NEW_MEMBER_APPROVAL_POSTS` | How many of a new member's posts wait for a moderator's approval (0, the default, turns it off) |
| `REGISTRATION_EMAIL_CONFIRM`, `STOPFORUMSPAM`, `STOPFORUMSPAM_MIN_CONFIDENCE`, `BLOCK_DISPOSABLE_EMAIL`, `BLOCKED_EMAIL_DOMAINS`, `REGISTRATION_MIN_SECONDS` | Sign-up spam checks |
| `SECURE_HSTS_SECONDS` | HSTS, once everything works over HTTPS |
| `IPB_PREFIX`, `OLD_URLS`, `IPB_ADDONS`, `IPB_ADDON_FILES` | The IPB import |
