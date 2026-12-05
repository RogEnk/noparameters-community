from django.test import Client, TestCase

from apps.accounts.models import MemberGroup, User
from apps.chat.models import ChatMessage
from apps.forums.models import Forum, ForumPermission, Mention, Post, Topic
from apps.ignoring import services
from apps.ignoring.models import IgnoredMember
from apps.messaging.models import Conversation, Message
from apps.messaging.services import add_message, start_conversation


def mention(user):
    return f'<a href="{user.get_absolute_url()}">@{user.username}</a>'


class IgnoreTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        members = MemberGroup.objects.create(name="Members")
        mods = MemberGroup.objects.create(name="Moderators", is_moderator=True)
        cls.forum = Forum.objects.create(name="General")
        ForumPermission.objects.create(forum=cls.forum, group=members, can_reply=True, can_start_topics=True)
        ForumPermission.objects.create(forum=cls.forum, group=mods, can_reply=True)
        cls.alice = User.objects.create_user("alice", "a@x.com", "pw", primary_group=members)
        cls.bob = User.objects.create_user("bob", "b@x.com", "pw", primary_group=members, signature="<p>bob sig</p>")
        cls.carol = User.objects.create_user("carol", "c@x.com", "pw", primary_group=members)
        cls.mod = User.objects.create_user("mod", "m@x.com", "pw", primary_group=mods)
        cls.topic = Topic.objects.create(forum=cls.forum, title="Planes", author=cls.alice)
        Post.objects.create(topic=cls.topic, author=cls.alice, is_first_post=True, content="<p>first</p>")
        cls.bob_post = Post.objects.create(topic=cls.topic, author=cls.bob, content="<p>bob says hi</p>")

    def login(self, user):
        client = Client()
        client.force_login(user)
        return client

    # Who can be ignored -----------------------------------------------------

    def test_staff_and_yourself_cant_be_ignored(self):
        self.assertTrue(services.can_ignore(self.alice, self.bob))
        self.assertFalse(services.can_ignore(self.alice, self.alice))
        self.assertFalse(services.can_ignore(self.alice, self.mod))
        with self.assertRaises(ValueError):
            services.ignore(self.alice, self.mod)

    def test_member_who_becomes_staff_stops_being_hidden(self):
        services.ignore(self.alice, self.bob)
        self.bob.secondary_groups.add(MemberGroup.objects.get(name="Moderators"))
        alice = User.objects.get(pk=self.alice.pk)
        self.assertEqual(services.ignored_ids(alice, "posts"), frozenset())
        self.assertFalse(services.ignores(self.alice, User.objects.get(pk=self.bob.pk), "messages"))
        self.assertTrue(IgnoredMember.objects.exists())  # kept, in case they stop being staff

    def test_ignored_ids_per_kind(self):
        services.ignore(self.alice, self.bob, posts=True, signatures=False, messages=False, chat=True, mentions=False)
        alice = User.objects.get(pk=self.alice.pk)
        self.assertEqual(services.ignored_ids(alice, "posts"), {self.bob.pk})
        self.assertEqual(services.ignored_ids(alice, "chat"), {self.bob.pk})
        self.assertEqual(services.ignored_ids(alice, "signatures"), frozenset())
        self.assertEqual(services.owners_ignoring(self.bob, "posts", [self.alice.pk, self.carol.pk]), {self.alice.pk})

    # Pages ------------------------------------------------------------------

    def test_profile_ignore_and_stop(self):
        client = self.login(self.alice)
        page = client.get(self.bob.get_absolute_url())
        self.assertContains(page, f'action="/settings/ignored/member/{self.bob.pk}/"')
        self.assertNotContains(client.get(self.mod.get_absolute_url()), "/settings/ignored/member/")
        response = client.post(f"/settings/ignored/member/{self.bob.pk}/", {"next": self.bob.get_absolute_url()})
        self.assertRedirects(response, self.bob.get_absolute_url())
        row = IgnoredMember.objects.get(owner=self.alice, ignored=self.bob)
        self.assertTrue(all(getattr(row, kind) for kind in IgnoredMember.KINDS))
        self.assertContains(client.get(self.bob.get_absolute_url()), "Stop ignoring")
        # An outside "next" is not followed.
        response = client.post(f"/settings/ignored/{self.bob.pk}/stop/", {"next": "https://evil.example/"})
        self.assertRedirects(response, "/settings/ignored/")
        self.assertFalse(IgnoredMember.objects.exists())
        self.assertEqual(client.post(f"/settings/ignored/member/{self.mod.pk}/").status_code, 302)
        self.assertFalse(IgnoredMember.objects.exists())

    def test_list_add_by_name_and_change(self):
        client = self.login(self.alice)
        response = client.post("/settings/ignored/", {"names": "Bob, carol", "posts": "on", "chat": "on"})
        self.assertRedirects(response, "/settings/ignored/")
        self.assertEqual(
            sorted(IgnoredMember.objects.values_list("ignored__username", "posts", "messages")),
            [("bob", True, False), ("carol", True, False)],
        )
        page = client.get("/settings/ignored/")
        self.assertContains(page, "bob")
        self.assertContains(client.post("/settings/ignored/", {"names": "mod, nobody", "posts": "on"}),
                            "No member called: nobody")
        self.assertContains(client.post("/settings/ignored/", {"names": "mod", "posts": "on"}),
                            "staff can&#x27;t be ignored")
        self.assertContains(client.post("/settings/ignored/", {"names": "bob"}), "Tick at least one thing")
        client.post(f"/settings/ignored/{self.bob.pk}/", {f"m{self.bob.pk}-messages": "on"})
        row = IgnoredMember.objects.get(ignored=self.bob)
        self.assertEqual((row.posts, row.messages), (False, True))
        # Someone else's ignore can't be changed.
        self.assertEqual(self.login(self.carol).post(f"/settings/ignored/{self.bob.pk}/stop/").status_code, 404)

    def test_topic_folds_ignored_posts_and_signatures(self):
        services.ignore(self.alice, self.bob, signatures=True)
        page = self.login(self.alice).get(self.topic.get_absolute_url()).content.decode()
        self.assertIn("You're ignoring <strong>bob</strong>", page)
        self.assertIn(f'id="post-{self.bob_post.pk}" data-post="{self.bob_post.pk}" hidden data-ignored', page)
        self.assertIn("bob says hi", page)  # still there for "Show anyway"
        self.assertNotIn("bob sig", page)
        other = self.login(self.carol).get(self.topic.get_absolute_url()).content.decode()
        self.assertNotIn("You're ignoring", other)
        self.assertIn("bob sig", other)

    def test_chatbox_gets_ignored_ids(self):
        services.ignore(self.alice, self.bob, posts=False, chat=True)
        page = self.login(self.alice).get("/").content.decode()
        self.assertIn(f'<script id="chat-ignored" type="application/json">[{self.bob.pk}]</script>', page)
        line = ChatMessage.objects.create(user=self.bob, username="bob", content="hi")
        self.assertEqual(line.as_dict()["user_id"], self.bob.pk)

    def test_mentions_from_ignored_members_dont_notify(self):
        services.ignore(self.alice, self.bob, mentions=True)
        client = self.login(self.bob)
        with self.captureOnCommitCallbacks(execute=True):
            client.post(f"/topic/{self.topic.pk}/reply/", {"content": f"<p>{mention(self.alice)} {mention(self.carol)}</p>"})
        self.assertEqual(list(Mention.objects.values_list("user__username", flat=True)), ["carol"])

        from apps.forums.mentions import notify_chat

        notify_chat(self.bob, [{"id": self.alice.pk}, {"id": self.carol.pk}])
        self.assertEqual(sorted(Mention.objects.values_list("user__username", flat=True)), ["carol", "carol"])

    # Private messages ------------------------------------------------------

    def test_ignored_member_cant_start_a_conversation(self):
        services.ignore(self.alice, self.bob, messages=True)
        response = self.login(self.bob).post(
            "/messages/new/", {"to": "alice, carol", "title": "Hi", "content": "<p>Hello</p>"})
        self.assertContains(response, "Can&#x27;t receive messages: alice")
        self.assertFalse(Conversation.objects.exists())
        # Only messages: with that off they can write again.
        IgnoredMember.objects.update(messages=False)
        response = self.login(self.bob).post("/messages/new/", {"to": "alice", "title": "Hi", "content": "<p>Hi</p>"})
        self.assertEqual(response.status_code, 302)

    def test_ignored_member_cant_add_you(self):
        convo = start_conversation(self.bob, [self.carol], "Group", "<p>hi</p>", notify=False)
        services.ignore(self.alice, self.bob, messages=True)
        response = self.login(self.bob).post(
            f"/messages/{convo.pk}/", {"action": "add_members", "members": "alice"})
        self.assertContains(response, "Can&#x27;t receive messages: alice")

    def test_shared_conversation_folds_their_messages_without_notifying(self):
        convo = start_conversation(self.carol, [self.alice, self.bob], "Group", "<p>hi all</p>", notify=False)
        services.ignore(self.alice, self.bob, messages=True)
        with self.captureOnCommitCallbacks(execute=True):
            message = add_message(convo, self.bob, "<p>bob here</p>")
        from apps.notifications.models import Notification

        self.assertEqual(list(Notification.objects.values_list("user__username", flat=True)), ["carol"])
        page = self.login(self.alice).get(f"/messages/{convo.pk}/").content.decode()
        self.assertIn(f'id="message-{message.pk}" hidden data-ignored', page)
        self.assertIn("Show this message anyway", page)
        self.assertEqual(Message.objects.count(), 2)
