"""Fill an empty forum with made-up sample content, for trying the forum out
and for taking the screenshots in docs/.

    python manage.py demo_data            # refuses if the forum has content
    python manage.py demo_data --password s3cret

Every member gets the same password (default "demo"). Never run it on a
live forum.
"""

import io
import math
import random
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.urls import reverse
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.utils import timezone
from PIL import Image, ImageDraw, ImageFont

from apps.accounts.models import MemberGroup
from apps.chat.models import ChatMessage
from apps.downloads import models as dl
from apps.events.models import Event
from apps.forums.models import Forum, ForumPermission, Post, PostReaction, Reaction, Topic, TopicSubscription
from apps.forums.services import create_reply, create_topic, edit_post, recount_forum, recount_topic
from apps.gallery import models as gal
from apps.gallery.services import make_thumbnail
from apps.messaging.services import add_message, start_conversation
from apps.daily import services as daily_services
from apps.daily.models import JOKE, DailyPost
from apps.pages.models import Banner, MotdQuote, Page, SidebarBlock
from apps.polls import services as polls
from apps.reports import services as reports
from apps.reports.models import Report

User = get_user_model()
rng = random.Random(7)

MEMBERS = [
    # name, title, colour, groups
    ("Kestrel", "Squadron leader", "#3b6ea5", ["Administrators"]),
    ("Nightjar", "Moderator", "#7a4fa3", ["Moderators"]),
    ("Pathfinder", "Navigator", "#2f8f6b", ["Members"]),
    ("Bluebird", "Wingman", "#c0612b", ["Members"]),
    ("Wingnut", "Ground crew", "#a33b4f", ["Members"]),
    ("Skylark", "Rookie", "#b08a1e", ["Members"]),
    ("Corsair", "Test pilot", "#455a64", ["Members"]),
    ("Halfpenny", "Mechanic", "#6d8f2f", ["Members"]),
]

FORUMS = [
    ("Squadron", None, [
        ("Announcements", "News from the squadron staff.", {"Members": "read"}),
        ("Mission planning", "Sign up for the weekly flights and plan the routes.", None),
    ]),
    ("Hangar talk", None, [
        ("General chat", "Anything and everything.", None),
        ("Aircraft and kit", "Joysticks, pedals, headsets and the planes we fly.", None),
        ("Help desk", "Stuck with something? Ask here.", None),
        ("Joke of the day", "A new dad joke every morning, posted by the forum.", None),
    ]),
    ("Staff room", None, [
        ("Moderators' lounge", "Only staff can see this forum.", {"Guests": None, "Members": None}),
    ]),
]

P = "<p>{}</p>".format

TOPICS = [
    ("Announcements", "Welcome to the new forum!", "Kestrel", [
        P("We've moved to a new home. Your old posts, messages and pictures all came "
          "with us, and you sign in with the same name and password as before.")
        + P("Have a look around, try a theme from the menu at the top, and say hello in the chatbox."),
        ("Bluebird", P("Looks great! The dark theme is easy on the eyes after a night flight.")),
        ("Pathfinder", P("Everything's here, even my first post from years ago :D")),
        ("Skylark", P("Found the Follow button. No more refreshing the page all day.")),
    ]),
    ("Mission planning", "Saturday night flight: coastal patrol", "Nightjar", [
        P("Wheels up at 20:00. We'll take off from the island strip, follow the coast north "
          "and land at the mountain field. Reply below if you're coming.")
        + "<ul><li>Two flights of four</li><li>Radio check at 19:45</li><li>Fuel: 60%</li></ul>",
        ("Corsair", P("Count me in. I'll lead the second flight.")),
        ("Wingnut", P("In, but I might be ten minutes late.")),
        ("Halfpenny", P("I'll bring the tanker for anyone who forgets the fuel plan again.")),
        ("Bluebird", P("Is that aimed at me? lol")),
    ]),
    ("Mission planning", "Route ideas for next month", "Pathfinder", [
        P("I'd like to try a long one: across the gulf with a refuelling stop. Thoughts?"),
        ("Kestrel", P("Good idea. Put a draft route in the downloads section and we'll vote.")),
    ]),
    ("General chat", "What got you into flying?", "Skylark", [
        P("For me it was an airshow when I was eight. What about you?"),
        ("Corsair", P("My grandad's stories. He flew transports for thirty years.")),
        ("Bluebird", P("Honestly? I bought a joystick by mistake and decided to use it.")),
        ("Wingnut", P("I tried to land on a motorway in a sim once and the rest is history.")),
        ("Pathfinder", P("Maps. I just like maps. The planes came later.")),
    ]),
    ("General chat", "Share a favorite flight screenshot", "Halfpenny", [
        P("I caught this sunset on our coastal patrol. The picture is an illustration made for the demo."),
        ("Nightjar", P("Those clouds make the approach look spectacular.")),
    ]),
    ("Aircraft and kit", "Best budget joystick in 2026?", "Bluebird", [
        P("My old stick is drifting. Anything good under 100?"),
        ("Halfpenny", P("Look for hall-effect sensors. They don't wear out like the old pots.")),
        ("Corsair", P("Second that. Add a cheap set of pedals later, they make a big difference.")),
    ]),
    ("Help desk", "Can't hear anyone on the voice server", "Wingnut", [
        P("Everyone else hears me, but I can't hear them. Any ideas?"),
        ("Nightjar", P("Check that the right output device is picked in the voice client's settings.")),
        ("Wingnut", P("That was it. It was sending everything to my monitor's speakers. Thanks!")),
    ]),
    ("Mission planning", "Sunday scenic flight: mountain lakes", "Skylark", [
        P("A relaxed sightseeing flight this Sunday. Bring any aircraft you enjoy and meet at the lake strip."),
        ("Pathfinder", P("I'll put together a route with a short break halfway.")),
        ("Bluebird", P("Count me in. I'll bring something slow enough to enjoy the scenery.")),
    ]),
    ("Mission planning", "Formation practice for beginners", "Corsair", [
        P("We'll practice steady turns and gentle speed changes. New pilots are welcome; no perfect formation required."),
        ("Skylark", P("That sounds just right for me. Is there a briefing beforehand?")),
        ("Corsair", P("Yes, we'll meet in voice chat fifteen minutes before departure.")),
    ]),
    ("General chat", "Favorite virtual airfields", "Pathfinder", [
        P("Which airfield do you return to most often, and what makes it memorable?"),
        ("Nightjar", P("The little one beside the lake. It is a lovely approach at dusk.")),
        ("Wingnut", P("Anywhere with a long runway and a forgiving crosswind.")),
    ]),
    ("General chat", "NASA video: how helicopters fly", "Skylark", [
        P("NASAaero has an introduction to rotary-wing flight. Sharing it for anyone curious about helicopters.")
        + P('<a href="https://www.youtube.com/watch?v=vmQbdM-pY94">https://www.youtube.com/watch?v=vmQbdM-pY94</a>'),
        ("Corsair", P("Interesting to see how much there is to learn beyond fixed-wing flying.")),
    ]),
    ("Aircraft and kit", "NASA animation: engine icing", "Halfpenny", [
        P("NASAaero shared this animation about engine icing. A useful starting point for a weather discussion.")
        + P('<a href="https://www.youtube.com/watch?v=uHiIsA7J8HI">https://www.youtube.com/watch?v=uHiIsA7J8HI</a>'),
        ("Pathfinder", P("A good reminder to check the weather before setting off.")),
    ]),
    ("Aircraft and kit", "Show us your controller setup", "Wingnut", [
        P("How do you arrange your controls? I'm looking for ideas that don't require a large desk."),
        ("Bluebird", P("A compact stick and a simple throttle work well for me.")),
        ("Halfpenny", P("Labeling the buttons helped more than buying another gadget.")),
    ]),
    ("Help desk", "Tips for smoother landings", "Skylark", [
        P("I tend to come in too fast in the simulator. What should I practice first?"),
        ("Nightjar", P("Try a consistent approach speed and leave yourself time to make small corrections.")),
        ("Skylark", P("Practicing a few circuits made a difference. Thank you!")),
    ]),
    ("Help desk", "Where are the screenshots saved?", "Bluebird", [
        P("I took a picture during our flight but can't find it. Where should I look?"),
        ("Corsair", P("Check your simulator's screenshot folder or its capture settings.")),
    ]),
    ("Moderators' lounge", "Plans for the anniversary event", "Kestrel", [
        P("Ten years next spring. Let's plan something big."),
        ("Nightjar", P("A formation flight and a screenshot contest?")),
    ]),
]

CHAT = [
    ("Pathfinder", "Morning all :)"),
    ("Bluebird", "Morning! Anyone up for a quick flight tonight?"),
    ("Corsair", "Maybe, after dinner"),
    ("Skylark", "First time in the chatbox, hi everyone :D"),
    ("Nightjar", "Welcome Skylark! Shout if you need anything"),
    ("Wingnut", "Who left their plane on the runway again? ;)"),
    ("Halfpenny", "Wasn't me :lol:"),
    ("Kestrel", "Briefing for Saturday is up in Mission planning"),
    ("Skylark", "The mountain lake route sounds fun!"),
    ("Pathfinder", "I'll share the route after the briefing :)"),
    ("Corsair", "Formation practice is open to beginners this week"),
    ("Bluebird", "I finally found my screenshot folder"),
    ("Halfpenny", "NASA's engine icing animation is interesting: https://www.youtube.com/watch?v=uHiIsA7J8HI"),
    ("Nightjar", "Coffee and checklists before takeoff!"),
    ("Wingnut", "The runway is clear this time, I promise ;)"),
    ("Skylark", "Thanks for the landing tips everyone"),
    ("Kestrel", "Looking forward to seeing everyone's pictures in the gallery"),
    ("Pathfinder", "Weather looks good for a virtual flight"),
    ("Bluebird", "See you all on Sunday!"),
    ("Corsair", "Safe virtual flying :)"),
]


def font(size):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow before 10.1
        return ImageFont.load_default()


def png(img, name):
    buffer = io.BytesIO()
    img.save(buffer, "PNG")
    return ContentFile(buffer.getvalue(), name=name)


def jpeg(img, name):
    buffer = io.BytesIO()
    img.convert("RGB").save(buffer, "JPEG", quality=88)
    return ContentFile(buffer.getvalue(), name=name)


def hex_rgb(colour):
    colour = colour.lstrip("#")
    return tuple(int(colour[i:i + 2], 16) for i in (0, 2, 4))


def avatar(name, colour):
    img = Image.new("RGB", (200, 200), hex_rgb(colour))
    draw = ImageDraw.Draw(img)
    draw.text((100, 100), name[0], fill="white", font=font(110), anchor="mm")
    return png(img, f"{name.lower()}.png")


def sky(width, height, seed, label=None):
    """A made-up picture: a sky gradient, a sun, clouds and a small plane."""
    r = random.Random(seed)
    top = (r.randint(20, 90), r.randint(60, 130), r.randint(150, 220))
    bottom = (r.randint(200, 255), r.randint(150, 220), r.randint(110, 190))
    img = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(img)
    for y in range(height):
        t = y / height
        draw.line([(0, y), (width, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bottom)))
    sun_x, sun_y = r.randint(width // 5, width * 4 // 5), r.randint(height // 3, height * 2 // 3)
    rad = height // 9
    draw.ellipse([sun_x - rad, sun_y - rad, sun_x + rad, sun_y + rad], fill=(255, 236, 170))
    for _ in range(r.randint(3, 6)):
        size = min(width, height * 1.6)
        cx, cy, w = r.randint(0, width), r.randint(0, height * 2 // 3), r.randint(int(size // 8), int(size // 4))
        for i in range(4):
            ox = cx + (i - 1.5) * w / 3
            draw.ellipse([ox - w / 4, cy - w / 7, ox + w / 4, cy + w / 7], fill=(250, 250, 255))
    # hills
    points = [(0, height)]
    for x in range(0, width + 20, 20):
        points.append((x, height * 0.8 + math.sin(x / width * 6 + seed) * height * 0.06))
    points.append((width, height))
    draw.polygon(points, fill=(40, 60, 50))
    # plane silhouette
    px, py, s = r.randint(width // 6, width * 5 // 6), r.randint(height // 6, height // 2), height / 18
    dark = (30, 30, 40)
    draw.polygon([(px - 3 * s, py), (px + 3 * s, py - 0.3 * s), (px + 3.4 * s, py), (px + 3 * s, py + 0.3 * s)], fill=dark)
    draw.polygon([(px - 0.3 * s, py), (px + 0.8 * s, py - 2.5 * s), (px + 1.4 * s, py - 2.5 * s), (px + 1.2 * s, py)], fill=dark)
    draw.polygon([(px - 0.3 * s, py), (px + 0.8 * s, py + 2.5 * s), (px + 1.4 * s, py + 2.5 * s), (px + 1.2 * s, py)], fill=dark)
    draw.polygon([(px - 3 * s, py), (px - 3.4 * s, py - 1.2 * s), (px - 2.6 * s, py - 1.2 * s), (px - 2.2 * s, py)], fill=dark)
    if label:
        draw.text((width / 2, height * 0.9), label, fill="white", font=font(height // 10), anchor="mm")
    return img


def banner():
    img = sky(1600, 220, 3)
    draw = ImageDraw.Draw(img)
    draw.text((60, 110), "Skyline Flyers", fill="white", font=font(84), anchor="lm",
              stroke_width=3, stroke_fill=(20, 30, 50))
    draw.text((64, 175), "A sample community running on Djangora", fill=(235, 240, 250), font=font(28), anchor="lm",
              stroke_width=2, stroke_fill=(20, 30, 50))
    return jpeg(img, "demo-banner.jpg")


ABOUT_ME = {
    "Kestrel": "Founded Skyline Flyers back when we all fitted in one hangar. I mostly fly vintage "
               "taildraggers and keep the servers running.",
    "Nightjar": "Night flying enthusiast and group-flight lead. Ask me about navigation without GPS.",
    "Bluebird": "Weekend pilot, slowly working through every airfield in the UK. Coffee first, then checklists.",
}


class Command(BaseCommand):
    help = "Fill an empty forum with made-up sample content (for trying it out and for screenshots)."

    def add_arguments(self, parser):
        parser.add_argument("--password", default="demo", help='Password for every sample member (default "demo").')
        parser.add_argument("--force", action="store_true", help="Run even if the forum already has content.")

    def handle(self, *args, password, force, **options):
        if not force and (Forum.objects.exists() or User.objects.filter(is_superuser=False).exists()):
            raise CommandError("This forum already has content. demo_data is only for an empty test forum.")
        self.now = timezone.now()
        with transaction.atomic():
            groups = self.groups()
            users = self.members(groups, password)
            forums = self.forums(groups)
            images = self.gallery(groups, users)
            posts = self.topics(forums, users, images)
            self.reactions(posts, users)
            self.messages(users)
            self.chat(users)
            self.poll_quote_and_reports(forums, users)
            self.edits(users)
            self.site(groups, posts)
            self.daily(forums, users)
            self.events(users)
            self.downloads(groups, users)
            self.moderation(forums, users, groups, password)
        # Noto Emoji smileys for the chatbox picker and posts.
        call_command("swap_emoticons", apply=True, add_missing=True, stdout=io.StringIO())
        self.stdout.write(self.style.SUCCESS(
            f"Sample forum ready. Sign in as Kestrel (admin), Nightjar (moderator) or Bluebird "
            f"(member), password \"{password}\"."
        ))

    def ago(self, **kwargs):
        return self.now - timedelta(**kwargs)

    def groups(self):
        spec = [
            ("Guests", dict(is_guest_group=True, can_use_messages=False, can_use_chat=False, can_view_members=False)),
            ("Members", dict(is_default=True, can_post_events=False)),
            ("Moderators", dict(is_moderator=True, can_post_events=True, can_refresh_motd=True,
                                name_prefix='<span style="color:#2f8f6b">', name_suffix="</span>")),
            ("Administrators", dict(is_admin=True, can_post_events=True, can_refresh_motd=True,
                                    name_prefix='<span style="color:#c0392b">', name_suffix="</span>")),
        ]
        groups = {}
        for order, (name, flags) in enumerate(spec):
            groups[name], _ = MemberGroup.objects.update_or_create(name=name, defaults={**flags, "sort_order": order})
        return groups

    def members(self, groups, password):
        users = {}
        for i, (name, title, colour, group_names) in enumerate(MEMBERS):
            user = User(
                username=name, email=f"{name.lower()}@example.com", title=title,
                primary_group=groups[group_names[0]], is_superuser=(i == 0), is_staff=(i < 2),
                date_joined=self.ago(days=900 - i * 90), last_activity=self.ago(minutes=i * 7),
                birthday_day=self.now.day if name in ("Bluebird", "Corsair") else rng.randint(1, 28),
                birthday_month=self.now.month if name in ("Bluebird", "Corsair", "Skylark") else rng.randint(1, 12),
                signature=P(f"<em>{title}, Skyline Flyers</em>") if i < 4 else "",
                about_me=P(ABOUT_ME[name]) if name in ABOUT_ME else "",
            )
            user.set_password(password)
            user.avatar.save(f"{name.lower()}.png", avatar(name, colour), save=False)
            user.save()
            users[name] = user
        return users

    def forums(self, groups):
        forums = {}
        for order, (category, _, children) in enumerate(FORUMS):
            cat = Forum.objects.create(name=category, is_category=True, sort_order=order)
            for child_order, (name, description, overrides) in enumerate(children):
                forum = Forum.objects.create(name=name, description=description, parent=cat, sort_order=child_order)
                forums[name] = forum
                overrides = overrides or {}
                for parent in (cat, forum):
                    for group in ("Guests", "Members", "Moderators"):
                        access = overrides.get(group, "read" if group == "Guests" else "post")
                        if access is None:
                            continue
                        ForumPermission.objects.get_or_create(
                            forum=parent, group=groups[group],
                            defaults=dict(can_view=True, can_read=True, can_start_topics=access == "post",
                                          can_reply=access == "post", can_upload=access == "post"),
                        )
        return forums

    def topics(self, forums, users, images):
        posts = []
        for t_index, (forum_name, title, author, items) in enumerate(TOPICS):
            start = self.ago(days=len(TOPICS) - t_index, hours=3)
            content = items[0]
            if title == "Share a favorite flight screenshot":
                image = images[0]
                content += str(format_html(
                    '<p><a href="{}"><img src="{}" alt="{}"></a></p>',
                    image.get_absolute_url(), image.file.url, image.title,
                ))
            topic = create_topic(forums[forum_name], users[author], title, content)
            first = topic.posts.get()
            Topic.objects.filter(pk=topic.pk).update(
                created_at=start, view_count=rng.randint(40, 600),
                is_pinned=forum_name == "Announcements", last_post_at=start)
            Post.objects.filter(pk=first.pk).update(created_at=start)
            posts.append(first)
            when = start
            for name, content in items[1:]:
                when += timedelta(minutes=rng.randint(20, 300))
                post = create_reply(topic, users[name], content)
                Post.objects.filter(pk=post.pk).update(created_at=when)
                Topic.objects.filter(pk=topic.pk).update(last_post_at=when)
                posts.append(post)
            recount_topic(Topic.objects.get(pk=topic.pk))
        for forum in Forum.objects.all():
            recount_forum(forum)
        for name in ("Bluebird", "Pathfinder"):
            for topic in Topic.objects.filter(forum__name="Mission planning"):
                TopicSubscription.objects.get_or_create(user=users[name], topic=topic)
        return posts

    def reactions(self, posts, users):
        kinds = list(Reaction.objects.filter(is_active=True))
        laugh = Reaction.objects.filter(is_laugh=True).first() or kinds[0]
        names = list(users)
        for post in posts:
            for name in rng.sample(names, rng.randint(0, 4)):
                if users[name].pk == post.author_id:
                    continue
                funny = "lol" in post.content or "motorway" in post.content or "mistake" in post.content
                PostReaction.objects.get_or_create(
                    post=post, user=users[name], defaults={"reaction": laugh if funny else rng.choice(kinds)})

    def messages(self, users):
        convo = start_conversation(users["Nightjar"], [users["Bluebird"]], "Saturday's flight",
                                   P("Could you fly lead for the first group on Saturday? You know the route best."), notify=False)
        add_message(convo, users["Bluebird"], P("Happy to. I'll post the waypoints on Friday."), notify=False)
        add_message(convo, users["Nightjar"], P("Perfect, thanks!"), notify=False)
        start_conversation(users["Kestrel"], [users["Bluebird"], users["Corsair"]], "Anniversary ideas",
                           P("Keep this one quiet for now: we're planning a surprise for the anniversary."), notify=False)
        start_conversation(users["Skylark"], [users["Bluebird"]], "Joystick question",
                           P("Which pedals did you end up buying? I'm thinking of getting some."), notify=False)
        convo = start_conversation(
            users["Pathfinder"], [users["Skylark"]], "Scenic route",
            P("Would you like to help choose the stops for Sunday's flight?"), notify=False,
        )
        add_message(convo, users["Skylark"], P("Yes! A lake and a mountain pass would be lovely."), notify=False)
        convo = start_conversation(
            users["Corsair"], [users["Nightjar"], users["Wingnut"]], "Formation practice",
            P("Can you help welcome the new pilots before practice?"), notify=False,
        )
        add_message(convo, users["Nightjar"], P("Happy to help with the briefing."), notify=False)
        start_conversation(
            users["Halfpenny"], [users["Bluebird"]], "Screenshot idea",
            P("The sunset pictures would make a nice gallery album."), notify=False,
        )

    def chat(self, users):
        for i, (name, text) in enumerate(CHAT):
            ChatMessage.objects.create(user=users[name], username=name, content=text,
                                       created_at=self.ago(minutes=(len(CHAT) - i) * 6))

    def poll_quote_and_reports(self, forums, users):
        """A topic with a poll, a reply that quotes another post, and two reports for the queue."""
        topic = create_topic(forums["Mission planning"], users["Nightjar"], "Next group flight: pick a night",
                             P("Let's find the night that suits most of us. Vote below, and change your mind any time."))
        poll = polls.save_poll(topic, {"title": "Next group flight", "public_votes": False, "questions": [
            {"text": "Which night suits you?", "multiple": False, "choices": ["Friday", "Saturday", "Sunday"]},
            {"text": "What would you like to fly?", "multiple": True,
             "choices": ["Warbirds", "Bush planes", "Airliners", "Helicopters"]},
        ]})
        nights, types = [list(q.choices.all()) for q in poll.questions.all()]
        for name, night, picks in (("Kestrel", 1, [0, 1]), ("Pathfinder", 1, [1]), ("Wingnut", 0, [0, 3]),
                                   ("Skylark", 2, [1, 2]), ("Corsair", 1, [0]), ("Halfpenny", 1, [2])):
            q1, q2 = poll.questions.all()
            polls.vote(poll, users[name], {q1.pk: [nights[night].pk], q2.pk: [types[i].pk for i in picks]})

        create_reply(topic, users["Skylark"], str(format_html(
            '<p>Saturday for me. <a href="{}">@Bluebird</a>, will you fly lead again?</p>',
            reverse("accounts:profile_short", args=[users["Bluebird"].pk]),
        )))

        joystick = Topic.objects.get(title="Best budget joystick in 2026?")
        quoted = joystick.posts.order_by("created_at")[1]
        create_reply(joystick, users["Bluebird"], str(format_html(
            '<blockquote class="ipsQuote" data-ipsquote="" data-ipsquote-contentapp="forums" '
            'data-ipsquote-contentcommentid="{}" data-ipsquote-timestamp="{}" data-ipsquote-userid="{}" '
            'data-ipsquote-username="{}"><div class="ipsQuote_contents">{}</div></blockquote>',
            quoted.pk, int(quoted.created_at.timestamp()), quoted.author_id, quoted.author.username,
            mark_safe(quoted.content),
        )) + P("Thanks, I'll look for hall-effect then. Ordered one this morning!"))

        airfields = Topic.objects.get(title="Favorite virtual airfields").posts.order_by("created_at")[2]
        reports.file_report(users["Skylark"], Report.POST, airfields, "off_topic",
                            "This reads like a joke reply, could it move to the lounge?")
        line = ChatMessage.objects.order_by("-created_at").first()
        reports.file_report(users["Pathfinder"], Report.CHAT, line, "spam")

    def edits(self, users):
        """Two edits of the coastal patrol plan, for the "Edited" note and the post's edit history."""
        post = Topic.objects.get(title="Saturday night flight: coastal patrol").posts.order_by("created_at")[0]
        nightjar = users["Nightjar"]
        for hours, old, new, reason in (
            (30, "Fuel: 60%", "Fuel: 80%", "Longer route, more fuel"),
            (6, "Radio check at 19:45", "Radio check at 19:40 on channel 2", ""),
        ):
            edit_post(post, nightjar, post.content.replace(old, new), reason=reason)
            when = self.ago(hours=hours)
            post.revisions.filter(pk=post.revisions.latest("pk").pk).update(edited_at=when)
            Post.objects.filter(pk=post.pk).update(edited_at=when)
            post.refresh_from_db()

    def moderation(self, forums, users, groups, password):
        """A forum moderator, a warning, and a new member's posts waiting for approval."""
        from apps.moderation import penalties
        from apps.moderation.models import ForumModerator
        from apps.pages.models import SiteSettings

        ForumModerator.objects.create(forum=forums["Mission planning"], user=users["Pathfinder"])
        corsair_post = Topic.objects.get(title="Best budget joystick in 2026?").posts.filter(
            author=users["Corsair"]).first()
        penalties.warn(
            users["Corsair"], users["Nightjar"], reason_text="Off topic or in the wrong place", points=1,
            expire_days=30, post=corsair_post,
            note_member="Please keep buying advice in Aircraft and kit. Thanks!",
            note_mods="Friendly nudge, first time.",
        )
        settings_row = SiteSettings.objects.filter(pk=1).first() or SiteSettings(pk=1)
        settings_row.new_member_approval_posts = 3
        settings_row.save()
        rookie = User(username="Contrail", email="contrail@example.com", primary_group=groups["Members"],
                      date_joined=self.ago(hours=5), last_activity=self.ago(minutes=3))
        rookie.set_password(password)
        rookie.avatar.save("contrail.png", avatar("Contrail", "#5b7fa6"), save=False)
        rookie.save()
        create_topic(forums["Help desk"], rookie, "Hello from a brand new pilot",
                     P("Hi all! Just joined. Is there a beginners' flight I can tag along on?"))
        create_reply(Topic.objects.get(title="Favorite virtual airfields"), rookie,
                     P("Lukla is terrifying and I love it."))

    def site(self, groups, posts):
        Banner.objects.create(image=banner(), alt_text="Skyline Flyers", is_active=True)
        Page.objects.create(
            title="Welcome to Skyline Flyers", slug="welcome", is_home=True,
            content=P("Skyline Flyers is a made-up flight-sim community used to show off Djangora.")
            + P("Join the chat on the forums, browse the gallery, or grab a mission file from the downloads."),
        )
        SidebarBlock.objects.create(title="Message of the day", kind=SidebarBlock.MOTD, position=0)
        SidebarBlock.objects.create(title="Joke of the day", kind=SidebarBlock.JOKE_OF_DAY, position=1)
        SidebarBlock.objects.create(title="Quote of the day", kind=SidebarBlock.QUOTE_OF_DAY, position=2)
        SidebarBlock.objects.create(title="Birthdays today", kind=SidebarBlock.BIRTHDAYS_TODAY, position=3)
        SidebarBlock.objects.create(title="Upcoming events", kind=SidebarBlock.UPCOMING_EVENTS, position=4)
        SidebarBlock.objects.create(
            title="Voice server", kind=SidebarBlock.HTML, position=5,
            html='<p style="margin:0">12 pilots online<br><small>Join us on the voice server '
                 'during flights.</small></p>')
        for post in posts:
            text = post.content
            if "lol" in text or "motorway" in text or "mistake" in text:
                MotdQuote.objects.get_or_create(
                    post=post, defaults={"text": text.replace("<p>", "").replace("</p>", ""),
                                         "author_name": post.author.username, "laughs": 3})

    def daily(self, forums, users):
        """A joke posted to its own forum each morning, as the forum's admin."""
        rule = DailyPost.objects.create(kind=JOKE, forum=forums["Joke of the day"], poster=users["Kestrel"], hour=7)
        daily_services.post(rule)

    def events(self, users):
        base = self.now.replace(hour=20, minute=0, second=0, microsecond=0)
        Event.objects.create(title="Saturday night flight", start=base + timedelta(days=2),
                             end=base + timedelta(days=2, hours=2), author=users["Nightjar"],
                             description=P("Coastal patrol. See the briefing in Mission planning."))
        Event.objects.create(title="Squadron anniversary", start=base + timedelta(days=12), all_day=True,
                             repeats_yearly=True, author=users["Kestrel"])
        Event.objects.create(title="Formation practice", start=base + timedelta(days=6),
                             author=users["Corsair"])

    def gallery(self, groups, users):
        cats = {}
        for order, (name, description) in enumerate([
            ("Screenshots", "The best shots from our flights."),
            ("Desk setups", "Show off your cockpit at home."),
        ]):
            cat = gal.Category.objects.create(name=name, description=description, sort_order=order)
            gal.CategoryPermission.objects.create(category=cat, group=groups["Guests"], can_view=True)
            for group in ("Members", "Moderators"):
                gal.CategoryPermission.objects.create(category=cat, group=groups[group], can_view=True,
                                                      can_upload=True, can_comment=True)
            cats[name] = cat
        album = gal.Album.objects.create(category=cats["Screenshots"], owner=users["Corsair"],
                                         name="Coastal patrol", description="Saturday's flight.")
        titles = ["Sunset over the bay", "Low pass", "Above the clouds", "Dawn patrol", "Mountain field",
                  "Formation", "Golden hour", "Heading home", "Cloud surfing", "Long way north",
                  "Lakeside approach", "Evening circuit", "Across the valley", "Morning departure"]
        names = list(users)
        images = []
        for i, title in enumerate(titles):
            img = sky(1600, 1000, 100 + i)
            upload = jpeg(img, f"sample-{i + 1}.jpg")
            image = gal.Image(category=cats["Screenshots" if i < 8 else "Desk setups"],
                              album=album if i < 4 else None, uploader=users[names[i % len(names)]],
                              title=title, created_at=self.ago(days=20 - i), view_count=rng.randint(10, 300))
            image.file.save(upload.name, upload, save=False)
            image.thumbnail.save(f"sample-{i + 1}_thumb.jpg", make_thumbnail(upload), save=False)
            image.save()
            images.append(image)
            if i == 0:
                gal.Comment.objects.create(image=image, author=users["Bluebird"], content=P("Wallpaper material!"))
                gal.Comment.objects.create(image=image, author=users["Skylark"], content=P("How do you get colours like that?"))
        return images

    def downloads(self, groups, users):
        cats = {}
        for order, (name, description) in enumerate([
            ("Missions", "Mission files for our group flights."),
            ("Liveries", "Paint schemes in the squadron's colours."),
            ("Tools", "Handy utilities and checklists."),
        ]):
            cat = dl.Category.objects.create(name=name, description=description, sort_order=order)
            dl.CategoryPermission.objects.create(category=cat, group=groups["Guests"], can_view=True,
                                                 can_download=False)
            for group in ("Members", "Moderators"):
                dl.CategoryPermission.objects.create(category=cat, group=groups[group], can_view=True,
                                                     can_download=True, can_submit=True, can_comment=True)
            cats[name] = cat
        files = [
            ("Missions", "Coastal patrol", "1.2", "Kestrel", True),
            ("Missions", "Gulf crossing (draft)", "0.9", "Pathfinder", True),
            ("Liveries", "Squadron blue", "2.0", "Corsair", True),
            ("Liveries", "Desert camo", "1.0", "Halfpenny", True),
            ("Tools", "Pre-flight checklist", "3.1", "Nightjar", True),
            ("Tools", "Radio frequencies card", "1.0", "Skylark", False),
        ]
        for i, (cat, title, version, who, approved) in enumerate(files):
            f = dl.File.objects.create(
                category=cats[cat], submitter=users[who], title=title, version=version,
                description=P(f"{title}, version {version}. Unzip it into your missions folder."),
                download_count=rng.randint(5, 250), view_count=rng.randint(20, 500), is_approved=approved,
                created_at=self.ago(days=30 - i * 3), updated_at=self.ago(days=10 - i),
            )
            content = ContentFile(b"Sample file for the Djangora demo.\n" * 200, name=f"{f.slug or 'file'}.zip")
            item = dl.Item(file=f, kind=dl.Item.UPLOAD, name=f"{title}.zip", size=content.size)
            item.upload.save(content.name, content, save=False)
            item.save()
            shot = jpeg(sky(1280, 800, 200 + i, label=title), f"screenshot-{i + 1}.jpg")
            screenshot = dl.Item(file=f, kind=dl.Item.SCREENSHOT, name=shot.name)
            screenshot.upload.save(shot.name, shot, save=False)
            screenshot.thumbnail.save(f"screenshot-{i + 1}_thumb.jpg", make_thumbnail(shot), save=False)
            screenshot.save()
        first = dl.File.objects.order_by("pk").first()
        dl.Comment.objects.create(file=first, author=users["Wingnut"], content=P("Works perfectly, thanks!"))
