from datetime import timedelta
from io import StringIO

from django.contrib.admin.sites import site
from django.core.management import call_command
from django.test import RequestFactory, TestCase
from django.utils import timezone

from apps.accounts.admin import UserAdmin
from apps.accounts.models import User
from apps.accounts.privacy import FORMER_MEMBER, erase_member, prune_ip_addresses
from apps.chat.models import ChatMessage
from apps.forums.models import Forum, Post, PostRevision, Topic
from apps.messaging.models import Conversation, Message
from apps.notifications.models import Notification


class EraseMemberTests(TestCase):
    def setUp(self):
        self.ann = User.objects.create_user("ann", "ann@example.com", "pass-ann-123")
        self.bob = User.objects.create_user("bob", "bob@example.com", "pass-bob-123")
        forum = Forum.objects.create(name="Chat")
        self.topic = Topic.objects.create(forum=forum, title="Hi", author=self.ann)
        self.post = Post.objects.create(topic=self.topic, author=self.ann, is_first_post=True,
                                        content="<p>hi</p>", ip_address="10.0.0.1")
        self.reply = Post.objects.create(topic=self.topic, author=self.bob, content="<p>yo</p>",
                                         ip_address="10.0.0.2", edited_by_name="ann")
        convo = Conversation.objects.create(title="Hello", starter=self.ann)
        self.message = Message.objects.create(conversation=convo, author=self.ann, content="hey",
                                              ip_address="10.0.0.1")
        self.note = Notification.objects.create(user=self.bob, kind="reply", actor=self.ann, text="replied to",
                                                url="/")
        self.chat = ChatMessage.objects.create(user=self.ann, username="ann", content="hello all")

    def test_edit_history_names_are_anonymised(self):
        mine = PostRevision.objects.create(post=self.reply, content="<p>old</p>", edited_by=self.ann,
                                           edited_by_name="ann")
        imported = PostRevision.objects.create(post=self.reply, content="<p>older</p>", edited_by_name="ann")
        erase_member(self.ann)
        mine.refresh_from_db()
        imported.refresh_from_db()
        self.assertEqual((mine.edited_by_id, mine.edited_by_name), (None, FORMER_MEMBER))
        self.assertEqual(imported.edited_by_name, FORMER_MEMBER)
        self.assertEqual(mine.content, "<p>old</p>")

    def test_removes_account_name_copies_and_ips_but_keeps_content(self):
        erase_member(self.ann)
        self.assertFalse(User.objects.filter(username="ann").exists())
        self.topic.refresh_from_db()
        self.post.refresh_from_db()
        self.reply.refresh_from_db()
        self.message.refresh_from_db()
        self.note.refresh_from_db()
        self.chat.refresh_from_db()
        self.assertEqual(self.topic.author_name, FORMER_MEMBER)
        self.assertEqual((self.post.author_name, self.post.ip_address, self.post.content),
                         (FORMER_MEMBER, None, "<p>hi</p>"))
        self.assertEqual(self.reply.edited_by_name, FORMER_MEMBER)
        self.assertIsNone(self.message.ip_address)
        self.assertEqual(self.note.actor_name, FORMER_MEMBER)
        self.assertEqual(self.chat.username, FORMER_MEMBER)
        # Other members' details are untouched.
        self.assertEqual((self.reply.author_name, self.reply.ip_address), ("bob", "10.0.0.2"))

    def test_member_deletes_own_account_with_password(self):
        self.client.force_login(self.ann)
        response = self.client.post("/settings/delete-account/", {"password": "wrong"})
        self.assertContains(response, "That isn&#x27;t your password.")
        self.assertTrue(User.objects.filter(pk=self.ann.pk).exists())
        response = self.client.post("/settings/delete-account/", {"password": "pass-ann-123"})
        self.assertContains(response, "Account deleted")
        self.assertFalse(User.objects.filter(pk=self.ann.pk).exists())
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_member_without_password_confirms_with_name(self):
        self.ann.set_unusable_password()
        self.ann.save()
        self.client.force_login(self.ann)
        self.client.post("/settings/delete-account/", {"confirm_name": "bob"})
        self.assertTrue(User.objects.filter(pk=self.ann.pk).exists())
        self.client.post("/settings/delete-account/", {"confirm_name": "ANN"})
        self.assertFalse(User.objects.filter(pk=self.ann.pk).exists())

    def test_staff_cannot_delete_themselves(self):
        self.ann.is_staff = True
        self.ann.save()
        self.client.force_login(self.ann)
        response = self.client.post("/settings/delete-account/", {"password": "pass-ann-123"})
        self.assertContains(response, "Staff accounts can't be deleted from here")
        self.assertTrue(User.objects.filter(pk=self.ann.pk).exists())

    def test_admin_delete_also_erases(self):
        request = RequestFactory().post("/")
        UserAdmin(User, site).delete_queryset(request, User.objects.filter(pk=self.ann.pk))
        self.post.refresh_from_db()
        self.assertEqual((self.post.author_name, self.post.ip_address), (FORMER_MEMBER, None))


class PruneIpAddressTests(TestCase):
    def test_clears_only_old_ip_addresses(self):
        ann = User.objects.create_user("ann", "ann@example.com", "x")
        topic = Topic.objects.create(forum=Forum.objects.create(name="Chat"), title="Hi", author=ann)
        now = timezone.now()
        old = Post.objects.create(topic=topic, author=ann, content="old", ip_address="10.0.0.1",
                                  created_at=now - timedelta(days=91))
        recent = Post.objects.create(topic=topic, author=ann, content="new", ip_address="10.0.0.2",
                                     created_at=now - timedelta(days=89))
        self.assertEqual(prune_ip_addresses(now=now), 1)
        old.refresh_from_db()
        recent.refresh_from_db()
        self.assertIsNone(old.ip_address)
        self.assertEqual(recent.ip_address, "10.0.0.2")

    def test_command_reports_count(self):
        out = StringIO()
        call_command("prune_ip_addresses", "--days", "30", stdout=out)
        self.assertIn("Cleared 0 old IP address(es).", out.getvalue())
