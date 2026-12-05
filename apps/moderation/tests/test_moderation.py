from datetime import timedelta

from django.core import mail
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.accounts.models import MemberGroup, User
from apps.chat.consumers import ChatConsumer
from apps.forums import permissions
from apps.forums import services as forum_services
from apps.forums.models import Forum, ForumPermission, Post, Topic, TopicSubscription
from apps.moderation import approval, penalties
from apps.moderation.models import ForumModerator, PendingPost, Warning, WarningReason
from apps.notifications.models import Notification
from apps.reports.models import Report


class Base(TestCase):
    def run_commit_hooks(self):
        return self.captureOnCommitCallbacks(execute=True)

    @classmethod
    def setUpTestData(cls):
        cls.guests = MemberGroup.objects.create(name="Guests", is_guest_group=True)
        cls.members = MemberGroup.objects.create(name="Members", can_use_chat=True)
        cls.mods = MemberGroup.objects.create(name="Mods", is_moderator=True)
        cls.helpers = MemberGroup.objects.create(name="Helpers")
        cls.hangar = Forum.objects.create(name="Hangar", is_category=True)
        cls.general = Forum.objects.create(name="General", parent=cls.hangar)
        cls.planes = Forum.objects.create(name="Planes", parent=cls.general)
        cls.other = Forum.objects.create(name="Other")
        for forum in (cls.general, cls.planes, cls.other):
            ForumPermission.objects.create(forum=forum, group=cls.guests)
            ForumPermission.objects.create(forum=forum, group=cls.members, can_reply=True, can_start_topics=True)
            ForumPermission.objects.create(forum=forum, group=cls.helpers, can_reply=True, can_start_topics=True)
            ForumPermission.objects.create(forum=forum, group=cls.mods, can_reply=True, can_start_topics=True)
        cls.alice = User.objects.create_user("alice", "a@x.com", "x", primary_group=cls.members, post_count=50)
        cls.newbie = User.objects.create_user("newbie", "n@x.com", "x", primary_group=cls.members)
        cls.mod = User.objects.create_user("mod", "m@x.com", "x", primary_group=cls.mods)
        cls.fmod = User.objects.create_user("fmod", "f@x.com", "x", primary_group=cls.members, post_count=10)
        ForumModerator.objects.create(forum=cls.general, user=cls.fmod)

    def setUp(self):
        self.topic = forum_services.create_topic(self.general, self.alice, "Hello", "<p>First</p>")
        self.elsewhere = forum_services.create_topic(self.other, self.alice, "Away", "<p>Other</p>")

    def fresh(self, user):
        return User.objects.get(pk=user.pk)


@override_settings(NEW_MEMBER_APPROVAL_POSTS=2)
class ApprovalTests(Base):
    def test_new_members_reply_is_held_until_approved(self):
        TopicSubscription.objects.create(user=self.alice, topic=self.topic)
        self.client.force_login(self.newbie)
        with self.run_commit_hooks():
            response = self.client.post(f"/topic/{self.topic.pk}/reply/", {"content": "<p>Hi all, @alice</p>"})
        self.assertRedirects(response, self.topic.get_absolute_url(), fetch_redirect_response=False)
        post = Post.objects.get(author=self.newbie)
        self.assertTrue(post.is_hidden)
        self.assertTrue(PendingPost.objects.filter(post=post, why="new_member").exists())
        self.topic.refresh_from_db()
        self.assertEqual(self.topic.reply_count, 0)
        self.assertEqual(self.fresh(self.newbie).post_count, 0)
        self.assertFalse(Notification.objects.filter(user=self.alice, kind="reply").exists())
        # Moderators of the forum are told; others can't see it.
        self.assertTrue(Notification.objects.filter(user=self.mod, kind="approval").exists())
        self.assertTrue(Notification.objects.filter(user=self.fmod, kind="approval").exists())
        self.client.force_login(self.alice)
        self.assertNotContains(self.client.get(self.topic.get_absolute_url()), "Hi all")

        self.client.force_login(self.fmod)
        page = self.client.get("/moderation/approval/")
        self.assertContains(page, "Hi all")
        pending = PendingPost.objects.get()
        with self.run_commit_hooks():
            self.client.post("/moderation/approval/", {"action": "approve", "pending": pending.pk})
        post.refresh_from_db()
        self.assertFalse(post.is_hidden)
        self.assertFalse(PendingPost.objects.exists())
        self.topic.refresh_from_db()
        self.assertEqual(self.topic.reply_count, 1)
        self.assertEqual(self.fresh(self.newbie).post_count, 1)
        self.assertTrue(Notification.objects.filter(user=self.alice, kind="reply").exists())
        self.assertTrue(Notification.objects.filter(user=self.newbie, kind="approval").exists())

    def test_held_topic_is_hidden_and_rejecting_deletes_it(self):
        self.client.force_login(self.newbie)
        response = self.client.post(f"/forum/{self.general.pk}/new-topic/", {"title": "Cheap", "content": "<p>Buy</p>"})
        self.assertRedirects(response, self.general.get_absolute_url(), fetch_redirect_response=False)
        topic = Topic.objects.get(title="Cheap")
        self.assertTrue(topic.is_hidden)
        self.general.refresh_from_db()
        self.assertEqual(self.general.topic_count, 1)
        pending = PendingPost.objects.get()
        approval.reject(pending, self.mod)
        self.assertFalse(Topic.objects.filter(title="Cheap").exists())
        self.assertFalse(PendingPost.objects.exists())

    def test_approved_topic_appears_and_holds_stop_after_enough_posts(self):
        topic = forum_services.create_topic(self.general, self.newbie, "Mine", "<p>x</p>")
        self.assertTrue(topic.is_pending)
        approval.approve(PendingPost.objects.get(), self.mod)
        topic.refresh_from_db()
        self.assertFalse(topic.is_hidden)
        self.general.refresh_from_db()
        self.assertEqual(self.general.topic_count, 2)
        reply = forum_services.create_reply(self.topic, self.newbie, "<p>two</p>")
        approval.approve(PendingPost.objects.get(post=reply), self.mod)
        third = forum_services.create_reply(self.topic, self.newbie, "<p>three</p>")
        self.assertFalse(third.is_pending)
        self.assertFalse(third.is_hidden)

    def test_moderators_and_experienced_members_are_not_held(self):
        self.assertIsNone(approval.hold_reason(self.alice, self.general))
        self.assertIsNone(approval.hold_reason(self.mod, self.general))
        quiet = User.objects.create_user("quiet", "q@x.com", "x", primary_group=self.members)
        ForumModerator.objects.create(forum=self.other, user=quiet)
        self.assertIsNone(approval.hold_reason(quiet, self.other))
        self.assertEqual(approval.hold_reason(quiet, self.general), "new_member")

    def test_forum_moderator_queue_only_has_their_forums(self):
        mine = forum_services.create_reply(self.topic, self.newbie, "<p>in general</p>")
        theirs = forum_services.create_reply(self.elsewhere, self.newbie, "<p>in other</p>")
        self.assertEqual([p.post for p in approval.queue_for(self.fmod)], [mine])
        self.assertEqual(len(approval.queue_for(self.mod)), 2)
        self.client.force_login(self.fmod)
        self.client.post("/moderation/approval/", {"action": "approve", "pending": theirs.pending.pk})
        theirs.refresh_from_db()
        self.assertTrue(theirs.is_hidden)
        self.client.force_login(self.alice)
        self.assertEqual(self.client.get("/moderation/approval/").status_code, 403)

    def test_moderator_approves_from_the_topic(self):
        held = forum_services.create_reply(self.topic, self.newbie, "<p>held</p>")
        self.client.force_login(self.mod)
        page = self.client.get(self.topic.get_absolute_url())
        self.assertContains(page, "Awaiting approval")
        response = self.client.post("/moderation/approval/", {
            "action": "approve", "pending": held.pending.pk, "next": self.topic.get_absolute_url(),
        })
        self.assertRedirects(response, self.topic.get_absolute_url(), fetch_redirect_response=False)
        held.refresh_from_db()
        self.assertFalse(held.is_hidden)

    def test_unhide_approves_and_held_posts_cannot_be_split(self):
        held = forum_services.create_reply(self.topic, self.newbie, "<p>held</p>")
        self.client.force_login(self.mod)
        response = self.client.post(f"/topic/{self.topic.pk}/move-posts/", {"posts": str(held.pk), "mode": "new"})
        self.assertRedirects(response, self.topic.get_absolute_url(), fetch_redirect_response=False)
        self.client.post(f"/post/{held.pk}/moderate/", {"action": "unhide"})
        held.refresh_from_db()
        self.assertFalse(held.is_hidden)
        self.assertFalse(PendingPost.objects.exists())
        self.assertEqual(self.fresh(self.newbie).post_count, 1)

    @override_settings(NEW_MEMBER_APPROVAL_POSTS=0)
    def test_off_by_default(self):
        self.assertIsNone(approval.hold_reason(self.newbie, self.general))


class WarningTests(Base):
    def warn(self, **kwargs):
        defaults = dict(reason_text="Spam", points=3, expire_days=30)
        defaults.update(kwargs)
        return penalties.warn(self.newbie, self.mod, **defaults)

    def test_warning_form_notifies_member_and_suspends(self):
        reply = forum_services.create_reply(self.topic, self.newbie, "<p>spam</p>")
        reason = WarningReason.objects.get(name="Spam or advertising")
        self.client.force_login(self.mod)
        self.assertContains(self.client.get(f"/moderation/warn/{self.newbie.pk}/?post={reply.pk}"), "spam")
        with self.run_commit_hooks():
            response = self.client.post(f"/moderation/warn/{self.newbie.pk}/", {
                "post": reply.pk, "reason": reason.pk, "reason_text": "", "points": 5, "expire_days": 180,
                "suspend": "3", "moderate_days": 0, "note_member": "Please stop.",
            })
        self.assertRedirects(response, reply.get_absolute_url(), fetch_redirect_response=False)
        warning = Warning.objects.get()
        self.assertEqual((warning.reason_text, warning.points, warning.post), ("Spam or advertising", 5, reply))
        self.assertAlmostEqual(warning.suspended_until, timezone.now() + timedelta(days=3), delta=timedelta(minutes=1))
        self.assertTrue(Notification.objects.filter(user=self.newbie, kind="warning").exists())
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Please stop.", mail.outbox[0].body)
        self.assertEqual(penalties.points(self.newbie), 5)

    def test_suspended_member_can_read_but_not_post(self):
        self.warn(suspend_days=2)
        self.client.force_login(self.newbie)
        page = self.client.get(self.topic.get_absolute_url())
        self.assertContains(page, "You've been given a warning")
        response = self.client.post(f"/topic/{self.topic.pk}/reply/", {"content": "<p>sneaky</p>"})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Post.objects.filter(author=self.newbie).exists())
        response = self.client.post(f"/post/{self.topic.posts.first().pk}/react/", {"reaction": 1},
                                    HTTP_X_REQUESTED_WITH="fetch")
        self.assertEqual(response.status_code, 403)
        # Call the check itself: going through database_sync_to_async here
        # would close the test's database connection on PostgreSQL.
        consumer = ChatConsumer()
        self.assertFalse(consumer.may_post.__wrapped__(consumer, self.fresh(self.newbie)))
        # "I understand" hides the warning; a short note stays while suspended.
        self.client.post("/moderation/my-warnings/", {})
        page = self.client.get(self.topic.get_absolute_url())
        self.assertNotContains(page, "You've been given a warning")
        self.assertContains(page, "You're suspended until")

    def test_lifting_ends_the_suspension(self):
        warning = self.warn(indefinite=True)
        self.assertTrue(penalties.is_indefinite(penalties.suspended_until(self.fresh(self.newbie))))
        self.client.force_login(self.mod)
        self.client.post(f"/moderation/warning/{warning.pk}/lift/")
        self.assertIsNone(penalties.suspended_until(self.fresh(self.newbie)))
        self.assertEqual(penalties.points(self.newbie), 0)
        self.client.force_login(self.newbie)
        self.client.post(f"/topic/{self.topic.pk}/reply/", {"content": "<p>sorry</p>"})
        self.assertTrue(Post.objects.filter(author=self.newbie, is_hidden=False).exists())

    def test_points_expire(self):
        warning = self.warn()
        Warning.objects.filter(pk=warning.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
        self.assertEqual(penalties.points(self.newbie), 0)

    def test_warning_can_hold_posts_for_approval(self):
        self.warn(moderate_days=7)
        post = forum_services.create_reply(self.topic, self.newbie, "<p>checked</p>")
        self.assertTrue(post.is_pending)
        self.assertEqual(post.pending.why, "warned")

    def test_who_may_warn_whom(self):
        self.assertFalse(penalties.can_warn(self.alice, self.newbie))
        self.assertFalse(penalties.can_warn(self.mod, self.fresh(self.mod)))
        other_mod = User.objects.create_user("mod2", "m2@x.com", "x", primary_group=self.mods)
        self.assertFalse(penalties.can_warn(self.mod, other_mod))
        mine = forum_services.create_reply(self.topic, self.newbie, "<p>x</p>")
        away = forum_services.create_reply(self.elsewhere, self.newbie, "<p>x</p>")
        self.assertTrue(penalties.can_warn(self.fmod, self.newbie, mine))
        self.assertFalse(penalties.can_warn(self.fmod, self.newbie, away))
        self.assertFalse(penalties.can_warn(self.fmod, self.newbie))
        self.assertFalse(penalties.can_warn(self.mod, self.fresh(self.fmod)))  # forum moderators too
        self.client.force_login(self.alice)
        self.assertEqual(self.client.get(f"/moderation/warn/{self.newbie.pk}/").status_code, 403)
        self.assertEqual(self.client.get(f"/moderation/member/{self.newbie.pk}/warnings/").status_code, 403)

    def test_member_sees_own_warnings_without_moderator_notes(self):
        self.warn(note_member="Read the rules", note_mods="Third time this week")
        self.client.force_login(self.newbie)
        page = self.client.get("/moderation/my-warnings/")
        self.assertContains(page, "Read the rules")
        self.assertNotContains(page, "Third time this week")
        self.client.force_login(self.mod)
        page = self.client.get(f"/moderation/member/{self.newbie.pk}/warnings/")
        self.assertContains(page, "Third time this week")
        self.assertContains(self.client.get(self.newbie.get_absolute_url()), "Warning points")


class ForumModeratorTests(Base):
    def test_scope_includes_subforums_and_groups(self):
        self.assertTrue(permissions.moderates(self.fmod, self.general))
        self.assertTrue(permissions.moderates(self.fmod, self.planes))
        self.assertFalse(permissions.moderates(self.fmod, self.other))
        self.assertTrue(permissions.moderates(self.mod, self.other))
        helper = User.objects.create_user("helper", "h@x.com", "x", primary_group=self.helpers)
        ForumModerator.objects.create(forum=self.other, group=self.helpers, include_subforums=False)
        self.assertTrue(permissions.moderates(helper, self.other))
        self.assertFalse(permissions.moderates(helper, self.general))
        self.assertEqual(approval.moderators_of(self.planes), {self.mod.pk, self.fmod.pk})

    def test_mod_tools_work_only_in_their_forums(self):
        reply = forum_services.create_reply(self.topic, self.alice, "<p>here</p>")
        away = forum_services.create_reply(self.elsewhere, self.alice, "<p>there</p>")
        self.client.force_login(self.fmod)
        self.client.post(f"/post/{reply.pk}/moderate/", {"action": "hide"})
        reply.refresh_from_db()
        self.assertTrue(reply.is_hidden)
        self.assertEqual(self.client.post(f"/post/{away.pk}/moderate/", {"action": "hide"}).status_code, 403)
        page = self.client.get(self.topic.get_absolute_url())
        self.assertContains(page, "Moderate topic")
        self.assertContains(page, "here")  # sees the hidden post
        self.assertNotContains(self.client.get(self.elsewhere.get_absolute_url()), "Moderate topic")
        # Moving only into forums they moderate.
        self.client.post(f"/topic/{self.topic.pk}/moderate/", {"action": "move", "forum": self.other.pk})
        self.topic.refresh_from_db()
        self.assertEqual(self.topic.forum, self.general)
        self.client.post(f"/topic/{self.topic.pk}/moderate/", {"action": "move", "forum": self.planes.pk})
        self.topic.refresh_from_db()
        self.assertEqual(self.topic.forum, self.planes)

    def test_forum_moderator_cannot_merge_into_other_forums(self):
        self.client.force_login(self.fmod)
        response = self.client.post(f"/topic/{self.topic.pk}/merge/", {"target": str(self.elsewhere.pk)})
        self.assertContains(response, "in a forum you don&#x27;t moderate")
        self.assertTrue(Topic.objects.filter(pk=self.topic.pk).exists())
        self.assertEqual(self.client.get(f"/topic/{self.elsewhere.pk}/merge/").status_code, 403)

    def test_forum_moderator_sees_only_warnings_from_their_forums(self):
        mine = forum_services.create_reply(self.topic, self.newbie, "<p>x</p>")
        away = forum_services.create_reply(self.elsewhere, self.newbie, "<p>x</p>")
        penalties.warn(self.newbie, self.mod, reason_text="Here", post=mine)
        penalties.warn(self.newbie, self.mod, reason_text="Elsewhere", post=away, note_mods="secret")
        self.client.force_login(self.fmod)
        page = self.client.get(f"/moderation/member/{self.newbie.pk}/warnings/")
        self.assertContains(page, "Here")
        self.assertNotContains(page, "Elsewhere")
        self.assertNotContains(page, "secret")

    def test_forum_moderator_can_edit_posts_in_their_forum(self):
        self.assertTrue(forum_services.can_edit(self.fmod, self.topic.posts.first()))
        self.assertFalse(forum_services.can_edit(self.fmod, self.elsewhere.posts.first()))

    def test_report_queue_is_scoped(self):
        mine = forum_services.create_reply(self.topic, self.alice, "<p>a</p>")
        away = forum_services.create_reply(self.elsewhere, self.alice, "<p>b</p>")
        self.client.force_login(self.newbie)
        with self.run_commit_hooks():
            self.client.post(f"/reports/new/post/{mine.pk}/", {"reason": "spam"})
            self.client.post(f"/reports/new/post/{away.pk}/", {"reason": "spam"})
        self.assertTrue(Notification.objects.filter(user=self.fmod, kind="report").exists())
        self.client.force_login(self.fmod)
        page = self.client.get("/reports/")
        self.assertContains(page, "Hello")
        self.assertNotContains(page, "Away")
        other = Report.objects.get(post=away)
        self.assertEqual(self.client.get(f"/reports/{other.pk}/").status_code, 404)
        self.assertEqual(Notification.objects.filter(user=self.fmod, kind="report").count(), 1)
