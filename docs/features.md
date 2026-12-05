# Feature tour

A walk through Djangora from a member's, a moderator's and an admin's point
of view. The screenshots come from the sample community that
`python manage.py demo_data` creates.

- [Front page](#front-page)
- [Topics and posts](#topics-and-posts)
- [Quoting posts](#quoting-posts)
- [Pictures and files in posts](#pictures-and-files-in-posts)
- [Polls](#polls)
- [Moving, merging and splitting](#moving-merging-and-splitting)
- [Reactions and pop-ups](#reactions-and-pop-ups)
- [Mentions](#mentions)
- [Notifications](#notifications)
- [Ranks and reputation](#ranks-and-reputation)
- [Unread content](#unread-content)
- [Search](#search)
- [RSS feeds and sitemap](#rss-feeds-and-sitemap)
- [Following topics by email](#following-topics-by-email)
- [Private messages](#private-messages)
- [Realtime chatbox](#realtime-chatbox)
- [Members page](#members-page)
- [Ignoring members](#ignoring-members)
- [Reporting content](#reporting-content)
- [Approving new members' posts](#approving-new-members-posts)
- [Warnings and suspensions](#warnings-and-suspensions)
- [Forum moderators](#forum-moderators)
- [Gallery](#gallery)
- [Downloads](#downloads)
- [Calendar and birthdays](#calendar-and-birthdays)
- [Message of the day](#message-of-the-day)
- [Themes](#themes)
- [Member profiles and accounts](#member-profiles-and-accounts)
- [Sandbox donations](#sandbox-donations)
- [Welcome page and site pages](#welcome-page-and-site-pages)
- [On a phone](#on-a-phone)
- [Administration](#administration)

## Front page

The front page puts the community first: the chatbox across the top, the
newest gallery images, then the forums with their post counts and latest
replies. The right-hand column holds sidebar blocks that admins set up
(message of the day, birthdays, upcoming events, or any HTML such as a voice
server or Discord widget), followed by who's online and forum statistics.

![Front page](images/forum-index.png)

Sections that aren't installed (see [Optional sections](admin-guide.md#optional-sections))
simply don't appear.

## Topics and posts

![A topic](images/topic.png)

- Categories and sub-forums, each with an optional icon and description.
- Categories on the forum index can be folded away. Members' choices follow
  them on every device; guests' are kept in their browser.
- Pinned, locked and hidden topics, view and reply counts, and paging.
- A rich-text editor (bold, lists, quotes, code, links, images) for posts,
  with pictures and files where the member's group may upload (see
  [Pictures and files in posts](#pictures-and-files-in-posts)).
- **Quote** and **multi-quote** other posts, and add a **poll** to a topic.
- **Drafts are saved as you type.** New topics, replies, post edits and
  private messages are kept in the browser a moment after each change. Come
  back to the page later and the draft is brought back, with a **Discard
  draft** button. Sending the post clears it, and so does signing out, so
  drafts don't linger on a shared computer. Drafts stay on that device (they
  are never sent to the server) and are thrown away after 30 days.

  ![A reply draft brought back](images/draft-restored.png)
- Members' avatars, group names (with colours from the group's name prefix
  and suffix), titles, post counts and signatures.
- Members edit their own posts; an "Edited" note records who, when and why,
  and every earlier version is kept (see [Edit history](#edit-history)).
- YouTube links in posts become a light player that only loads the video
  when clicked, so long topics stay fast.
- **Search** across post text and topic titles, with filters (see
  [Search](#search)), limited to what the member may read.
- **Moderation:** moderators pin, lock, hide, move or delete topics, and hide
  or delete single posts, right from the topic page, and can merge and split
  topics (see [below](#moving-merging-and-splitting)).

Who may see, read, start topics, reply, upload and download is set per forum
and per member group. See [Member groups and permissions](admin-guide.md#member-groups-and-permissions).

## Edit history

![The Edited note under a post](images/edited-note.png)

Each time a post is edited, the text it replaces is saved. The post shows
**Edited** with the date, time and editor, plus the reason when the editor gave
one in the optional **Reason for edit** box.

The post's author and moderators also see a **History** link. It lists every
version, newest first, with what changed in each edit highlighted (words
added in green, removed in red) and the full version a click away.

![A post's edit history](images/edit-history.png)

- **Restore this version** (the author, while they may still edit the post,
  and moderators) puts an earlier text back. It counts as a new edit, so the
  text it replaces stays in the history too.
- **Remove** (moderators only) blanks a saved version's text, for example when
  an edit took out personal details. Who edited it and when are kept.
- Saving without changing anything doesn't add an edit.
- Edits imported from IPB 4 keep their history when IPB logged them (see
  [Importing from IPB 4](importing-from-ipb.md)).

## Quoting posts

**Quote** under a post puts it in the reply editor; select some of its text
first to quote only that part. **+ Multi-quote** collects several posts, from
any page of the topic, and the bar at the bottom quotes them all at once.
Quotes show who wrote them and when, with a link back to the original post,
and the quoted member gets a line in their [notifications](#notifications).
Quotes in posts imported from IPB look and work the same way.

![A quoted reply, with two more posts picked for a multi-quote](images/quote-multiquote.png)

## Pictures and files in posts

Where a member's group may upload in a forum, they can drag pictures or files
into the editor, paste them, or use the picture and paperclip buttons. Each
file is uploaded straight away; pictures appear in the post and other files
become a download link.

![A picture added to a reply](images/post-upload.png)

- Admins set the largest file (20 MB by default), the file types allowed and
  the longest side of photos (bigger ones are shrunk to 2000 pixels) in
  [Site settings](admin-guide.md#site-settings).
- Files that could run as part of the site, such as `.html`, `.svg` or
  `.php`, are never accepted, whatever the settings say.
- File downloads check the forum's *Can download* permission. Uploads that
  never make it into a post are removed after a day.

## Polls

A topic can have a poll with up to ten questions, each with up to twenty
choices, and each allowing one answer or several. Add one when starting a
topic, or later with **+ Add a poll to this topic**. Members vote once and can take their vote
back while the poll is open; **Show results** lets anyone peek first. Forum
lists mark topics with a poll.

| | |
| --- | --- |
| ![Voting in a poll](images/poll-vote.png) | ![Poll results](images/poll-results.png) |

The topic's starter (until the topic is locked) and moderators can edit,
close, reopen or delete the poll. A poll can close itself at a set time, and
can show who picked each choice. Polls come across in the
[IPB import](importing-from-ipb.md) with their votes.

## Moving, merging and splitting

Moderators tick posts in a topic and choose **Split into new topic** or
**Move to another topic**, or merge a whole topic into another one. Old links
to merged topics and moved posts still lead to them, and a topic's poll is
kept when topics are merged.

![Two posts ticked for splitting](images/split-posts.png)

## Reactions and pop-ups

Members react to posts with one of the reaction kinds (Like, Haha, Thanks,
Confused, Sad and Dislike out of the box), one per post. Clicking it again takes it
back, and hovering a count shows who reacted.

![Picking a reaction](images/reaction-picker.png)

When someone reacts to your post, a pop-up appears straight away on every
page you have open. If you weren't online, the reactions you missed pop up
on your next visit.

![A reaction pop-up](images/reaction-toast.png)

Admins rename, reorder or switch off reaction kinds, and pick each one's
picture from the bundled Noto Emoji set.

## Mentions

Type `@` and the start of a member's name in the post editor or chatbox to
choose a matching member. Mentions link to profiles and give recipients a
pop-up, immediately or on a later visit, and a line in their notifications;
they do not send email. Post notifications are limited to members who can
read the forum.

![Picking a member to mention](images/mention-picker.png)

## Notifications

The bell in the header keeps a history of what happened for the member:
mentions, quotes of their posts, reactions, replies in topics they follow, new
private messages, and (for moderators) new reports. The count updates live on
every open page. Several replies in the same topic share one line ("+2 more"),
and each line links to the first thing not yet seen.

![The notification bell](images/notifications-bell.png)

**See all notifications** opens the full list, and **Mark all read** clears
the count. Read lines are kept for 90 days and unread ones for a year; the
hourly digest job tidies them away. Pop-ups still appear as before: the bell
is the record of them.

## Ranks and reputation

Next to each post, under the member's picture, is a **reputation bar**. Each
reaction to a member's posts adds its value to their reputation: +1 for Like,
Haha and Thanks, nothing for Confused and Sad, and -1 for Dislike. Reaching a
level lights another green segment, or a red one when reputation is below zero.
The highest level turns the bar into a gold crown, and the lowest into a
blood-red bar with horns.

Negative reactions such as Dislike are only offered in forums an admin opens
to them. A forum can also keep its reputation to itself: reactions there build
a separate bar, shown only in that forum and marked with its name, and never
change members' site-wide reputation. That suits a "roast zone" where
thumbs-down are part of the fun.

![Reputation bars and ranks next to posts](images/ranks-reputation.png)

![The top and bottom reputation levels](images/reputation-crown.png)

Below the member's group is their **rank**, with an icon. Ranks go up with
post count, and the site uses one **rank theme** at a time:

- **Military** (the default): Cadet, Airman, Corporal, Sergeant, Staff
  Sergeant, Second and First Lieutenant, Captain, Major, Lieutenant Colonel,
  Colonel, then Brigadier, Major, Lieutenant and full General, with insignia.
- **Peasant to Monarch**: Peasant, Villager, Squire, Guard, Knight, Noble,
  Peer of the Realm, Magnate, Grand Noble, Heir to the Throne, Monarch.
- **Aviation Career**: Passenger up to Airline Captain, Test Pilot and Astronaut.
- **Ages of Life**: Newborn, Toddler, Kid, Teenager ... Old Timer, Elder,
  Ancient, Fossil.
- **Corporate Ladder**: Intern up to CEO and Chairman of the Board.
- **Gamer**: Noob, Rookie, Player ... Grandmaster, Legend, Godlike.

Members can set their gender on **Edit profile** (Female, Male or Prefer not
to say). Ranks with gendered titles then follow it: Dame or Knight, Baroness or
Baron, Princess or Prince, Queen or King, Girl or Boy. Members who don't say get
the gender-neutral title shown above. Gender isn't shown anywhere else.

The first rank needs 0 posts, the second 10, then 25, 50, 100 and on up to
10,000 for the top rank. Both show on profiles too, and admins can change every name and number.

## Unread content

Signed-in members see what's new since they last read it. Forums with unread
topics have a coloured icon (read ones are grey), unread topics are bold with a
dot that jumps straight to the first unread post, and **Unread content** (under
Forums, and on the forum index) lists every unread topic across the forums the
member can read.

![Unread content](images/unread-content.png)

- **Mark forum read** (on a forum, including its subforums) and **Mark all
  read** clear the markers in one click.
- Posts older than the unread window (admin > *Site settings*, 30 days by
  default) and from before a member joined always count as read.
- Old IPB links ending in `?do=getNewComment` or `?do=getLastComment` still
  work, and the IPB import brings each member's read markers across.
- It stores one marker per member and forum or topic read, not one per post,
  and the hourly digest job prunes markers older than the window.

## Search

**Search** in the menu, or the box at the top of every page, looks through
post text and topic titles (PostgreSQL full-text search, with a simple
fallback on SQLite). Open **Filters** to narrow it down:

![Search with filters, showing topics sorted by replies](images/search-filters.png)

- **Forum:** one forum and the forums below it. Only forums the member may
  read are listed.
- **Posted by:** one or more member names, separated by commas (names are
  suggested as you type). Leave the words empty to list everything a member
  has posted; **Search all posts** on a profile does just that.
- **From** and **To:** dates the posts were written, both days included.
- **Show:** each matching post, or **Topics**, with each topic that has a
  match listed once, with its replies, views and last post date.
- **Sort by:** newest or oldest first, or the topics with the most replies
  or views.
- **Search topic titles only** skips the post text.

The filters stay in place when moving between pages of results.

## RSS feeds and sitemap

Feed readers can follow new topics. The forum index and each forum have an
**RSS** link, and browsers and feed readers find the feeds on their own:

![The RSS link on a forum](images/forum-rss.png)

- `/forums/rss/`: the 20 newest topics in the whole forum.
- `/forums/forum/<id>/rss/`: the 20 newest topics in one forum and the
  forums below it.

Each entry has the topic title, the start of its first post, who started it
and its forum. Feeds are the same for everyone, so they only show what a
visitor who isn't signed in may read: forums the guest group can't read have
no feed and are left out of the forum-wide one.

For search engines, `/forums/sitemap.xml` lists the forum index, the forums
and every topic a guest may read, with each topic's last post date, and
`/robots.txt` at the site root points to it and keeps search engines out of
search results and the admin. Add the sitemap address in Google Search
Console or Bing Webmaster Tools to have new topics found sooner.

(The addresses above assume the forum lives under `/forums/`. With the forum
at the site root, they are `/rss/`, `/sitemap.xml` and so on.)

## Following topics by email

**Follow** at the top of a topic emails its new replies to the member,
**Immediately** or as a **Daily digest** or **Weekly digest**. Everything a
member follows is listed on one page, where they change the frequency or
unfollow.

![Followed topics](images/followed-topics.png)

- Immediate emails are limited to one per topic until the member visits it
  again, so a busy topic can't flood an inbox.
- Digests list the new replies in every topic followed that way, up to five
  per topic.
- Every email carries an unsubscribe link that works without signing in, and
  mail apps show their own "Unsubscribe" button for it.
- Nobody is emailed about their own replies, hidden posts, or topics they can
  no longer read.

## Private messages

Conversations between two or more members, with an unread count in the
header. Members can leave a conversation; a new reply brings them back.

When writing a new message or adding members, member names are suggested
as you type; pick several, separated by commas. Only members who can receive
messages are suggested.

![Member names suggested in a new message](images/message-lookup.png)

Members manage their own inbox: tick conversations to **Mark read**,
**Mark unread** or **Delete** them, or **Delete all** after confirming in a
pop-up. Deleting only removes a conversation from that member's inbox; the
others keep it. If someone replies, it comes back showing only the new
messages. Once nobody has a conversation in their inbox any more it is
deleted for good. Marking a conversation unread sends no email or pop-up.

The member who started a conversation can **Add members** to it later, and
chooses whether the new members can read the earlier messages or only those
from when they joined. A short note in the conversation tells everyone who
was added and whether they can see the history.

![Inbox](images/messages-inbox.png)

![A conversation](images/messages-conversation.png)

Which groups may use private messages is a setting on each member group.

A new message pops up on every page the recipient has open, and stays until
they dismiss it; messages that arrived while they were away pop up on their
next visit. Under the inbox each member picks how new messages are emailed:
**Immediately**, **Daily digest**, **Weekly digest** or **Never**.
"Immediately" is skipped while the member has a page of the forum in view,
since the pop-up already reached them, and after one email they get no more
about that conversation until they have read it. Every email has a link to
stop message emails without signing in.

## Realtime chatbox

The chatbox at the top of the front page updates live over a WebSocket, with
no page reloads. It has a smiley picker (the bundled Noto Emoji, or your own
images), YouTube links that play in place, @mentions, and a short delay between
messages to stop flooding. The smiley row folds away behind the smiley button
next to **Send**, and the browser remembers whether it was open.

![The chatbox with its smileys open](images/chat-smileys.png)

Moderators delete messages for everyone with one click, and members can
report a line to them. Which groups may post in it is a setting on each member
group, and visitors who aren't signed in can read along.

## Ignoring members

A member can **Ignore** someone from their profile, or add several names on
the **Ignored members** page (linked from their own profile). Ignoring folds
that member's posts, private messages and chatbox lines away behind a
"Show anyway" button, hides their signature, and stops their @mentions
popping up. For each ignored member you choose what is hidden; with private
messages hidden, they also can't start a conversation with you or add you to
one, and their messages in conversations you share aren't emailed or popped
up. The ignored member isn't told.

Moderators and administrators can't be ignored, so warnings and moderation
notes are always seen. A member who becomes staff stops being hidden.

![The Ignored members page](images/ignored-members.png)

## Members page

**Members** in the menu lists everyone, with their group, rank, post count,
join date, last visit and reputation. Search by name (names are suggested as
you type) and narrow it down by group, when they joined, when they were last
active and how many posts they have. Sort by name, posts, reputation, join
date or last activity.

![The Members page](images/members.png)

Which groups may open it is a setting on each member group (*Can see the
member list*); the sample community hides it from guests.

## Reporting content

Signed-in members can **Report** a post, a private message or a chatbox line
to the moderators. They pick a reason (spam, abuse, off topic, illegal or
copyrighted, or something else) and can add a note. Only moderators see
reports.

![Reporting a post](images/report-dialog.png)

Moderators get a pop-up and a line in their bell, and a **Reports** count in
the header leads to the queue. Further reports of the same item join the same
line, so each item appears once.

![The report queue](images/report-queue.png)

Each report keeps a copy of the content as it was when it was reported, so
moderators can judge it even after it's edited or deleted, and without
joining a private conversation. From the report they can **Hide** or
**Delete** the content, **Close** the report, close it with no action, add a
comment for the other moderators, or reopen it later. Everything done is
listed on the report.

![A report, with its history and the moderator's buttons](images/report-detail.png)

## Approving new members' posts

When the Site settings ask for it, a new member's first few posts wait for a
moderator before anyone else sees them. A held topic or reply isn't counted,
isn't emailed to followers and doesn't notify anyone it mentions until it's
approved. The member is told their post will appear once it's approved, and
moderators get a line in their bell and an **Approval** count in the header.

![Posts waiting for approval](images/approval-queue.png)

**Approve** shows the post and sends everything that was held back; **Delete**
removes it (a held first post takes its topic with it), and the member gets a
line in their bell either way. Moderators also see held posts in place in the
topic, marked *Awaiting approval*, with the same buttons. Once a member has
that many approved posts, they post straight away. Moderators never wait.

![A held reply in its topic](images/approval-in-topic.png)

## Warnings and suspensions

Moderators can **Warn** a member from any of their posts or from their
profile. A warning has a reason, points that expire after a while, a message
to the member and a note only moderators see. It can also:

- **Suspend** the member for a few days or until a moderator lifts it. They
  can still sign in and read, but can't post, reply, chat, send messages,
  react or report.
- **Approve their posts** for a number of days, holding them in the approval
  queue like a new member's.

Ready-made reasons (set in the admin) fill in the points and penalties.

![Warning a member](images/warn-member.png)

The member gets a line in their bell and an email, and the warning stays at
the top of every page until they click **I understand**. They can see their
warnings, and their points, under *Warnings* on their profile.

![The warning a member sees](images/warning-banner.png)

Moderators see a member's points, any suspension and their warning history on
their profile. **Lift warning** takes one back at once: its points,
suspension and post checks stop. Staff and moderators can't be warned.

![A member's warnings, as moderators see them](images/member-warnings.png)

## Forum moderators

Besides moderator groups, which look after every forum, a member or a group
can moderate just some forums (and the forums inside them). Forum moderators
get the moderator tools there: hiding, deleting, moving, merging and
splitting, editing posts, locked topics, polls, the approval queue and the
reports of posts in those forums. They move and merge only into forums they
moderate, and can warn members over posts there if allowed. The gallery,
downloads, chatbox and message of the day stay with the moderator groups.

## Gallery

Categories of images, optional albums inside them (public, or visible only to
their owner), comments, and view counts. The newest images also show on the
front page.

![Gallery](images/gallery.png)

![An image page](images/gallery-image.png)

Clicking an image opens a full-screen viewer: click again to switch between
fit-to-screen and actual size, use the arrow keys or swipe for the next one,
and close it with Esc or Back.

![Full-screen viewer](images/gallery-viewer.png)

Per category and member group, admins choose who may view, upload and
comment.

## Downloads

A file library with categories, versions, screenshots, links, download and
view counts, and comments.

![Downloads](images/downloads.png)

![A file's page](images/downloads-file.png)

- **Permissions** per category and member group: view, download, submit and
  comment. A bulk action sets one group's rights on many categories at once.
- **Approval queue:** files that members submit can wait for a moderator.
  Moderators see the waiting count at the top of Downloads, and approve or
  reject each file there or on its page.

  ![Approval queue](images/downloads-queue.png)

- **Permission-checked downloads:** the download button goes through the
  forum, which checks the member's rights before the file is sent. The web
  server can do the sending (Apache with mod_xsendfile, or nginx with
  X-Accel-Redirect) so large downloads are fast and resumable. The admin
  shows the exact web server lines and has a **Check now** button that tests
  the chosen method before members rely on it.
  See [Download delivery](admin-guide.md#download-delivery).

## Calendar and birthdays

A month view with events (one-off or yearly, all-day or timed) and members'
birthdays. Groups with *Can post events* add their own events; sidebar
blocks show today's or this month's birthdays and the upcoming events.

![Calendar](images/calendar.png)

## Message of the day

A sidebar block that shows one funny quote from the forum each day: the same
quote for everyone all day, and a new one at midnight. The quotes are picked
from the posts members laughed at most, moderators add more with **Add to
MOTD** on any post, and admins edit or retire them. Visitors only ever see
quotes from posts they're allowed to read. Groups with *Can refresh MOTD*
get a ↻ button to see another quote.

## Quote and joke of the day

Two more sidebar blocks: a quote of the day and a dad joke of the day. Everyone
sees the same one all day and a new one comes at midnight, and nothing repeats
until every item has had its turn. A joke's punchline stays hidden until the
reader clicks **Tell me**. Groups with *Can refresh MOTD* get the ↻ button
here too.

![Joke and quote of the day](images/joke-and-quote-of-the-day.png)

Djangora comes with about 125 dad jokes written for it and 100 quotes from
people long gone (public domain), and admins can switch any off, edit them,
or paste in their own. The admin can also post each day's joke or quote to the
forum: a new topic every morning in a chosen forum, or a new reply in one
running topic.


Members choose a theme from the footer, and it follows them on every device
they sign in on. Visitors' choices are kept in a cookie.

| | |
| --- | --- |
| **Classic** ![Classic](images/theme-classic.png) | **Warbird** ![Warbird](images/theme-warbird.png) |
| **Barnstormer** ![Barnstormer](images/theme-barnstormer.png) | **Cold War** ![Cold War](images/theme-coldwar.png) |
| **Flight Ops** ![Flight Ops](images/theme-flightops.png) | |

The admin pages follow the signed-in member's theme too (see
[Administration](#administration)).

## Member profiles and accounts

![A profile](images/profile.png)

- Profiles with avatar, title, rank, reputation, group, join date, post count,
  last visit, About me, signature and recent posts.
- Members edit their avatar, title, rich-text About me, signature, email and
  birthday, and change their password or reset it by email. Chatbox avatars
  link to their authors' profiles.
- Sign in with the member name or the email address, or with a **passkey**
  (fingerprint, face or device PIN). Members add passkeys on their profile's
  Passkeys page; the sign-in page then offers "Sign in with a passkey".

  ![The Passkeys page](images/passkeys.png)

- Sign-up is protected against spam: an emailed confirmation link,
  StopForumSpam lookups, a list of over 10,000 throwaway mail services, a
  hidden trap field and a minimum time to fill in the form. Each check can be
  switched off. See [Spam sign-ups](DEPLOY.md#spam-sign-ups).
- Members can **delete their account** from their profile, after entering
  their password (or their member name, if they have no password). Their
  profile, reactions, votes, follows, notifications and passkeys go, and
  their name and IP address are cleared from their posts, messages, comments
  and uploads, which stay and show "Former member". Staff accounts are
  deleted by another administrator instead.
- IP addresses saved with posts, messages and comments are cleared after 90
  days by the hourly job.

## Sandbox donations

The experimental donation feature supports PayPal **sandbox testing only**,
not real payments. Testers can try one-time and monthly checkout; named
donation administrators manage settings and annual targets after passkey
verification. While sandbox checkout is enabled, staff can preview all
annual targets on the sandbox donation page and the current year in the
forum sidebar. These are test amounts, not community donations. Members may
opt in to a clearly labeled sandbox supporter badge.

![The sandbox donation page, with the staff preview of the annual targets](images/donations.png)

The PayPal client secret is stored encrypted and can't be displayed again
after it's saved, so the settings panel only ever shows the client and webhook
ids. (The screenshots use made-up ids.)

![Donation settings, after passkey verification](images/donation-settings.png)

See [Donation administration](admin-guide.md#donation-administration) for
setup, reconciliation and the limitations before any live launch.

## Welcome page and site pages

Admins write pages in the admin with a rich-text editor. One of them can be
the welcome page at the site root, with the forum at `/forums/` (or the forum
can live at the root itself). Pages can also be linked from the header.

![Welcome page](images/welcome-page.png)

The banner across the top of every page and the browser-tab favicon are
uploaded in the admin too.

## On a phone

Every page adapts to small screens: the sidebar moves below the content, and
posts put the author above the text.

| | |
| --- | --- |
| ![Front page on a phone](images/phone-index.png) | ![A topic on a phone](images/phone-topic.png) |

## Administration

Most settings are managed in the "Djangora administration" site, which follows
the signed-in member's theme. Donation administration uses a separate
passkey-protected panel. Here is the main admin in Flight Ops:

![Admin in the Flight Ops theme](images/admin-index.png)

The [Admin guide](admin-guide.md) goes through each section.
