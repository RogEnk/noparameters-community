from django.test import TestCase

from apps.accounts.models import MemberGroup, User
from apps.forums import history
from apps.forums.models import Forum, ForumPermission, Post, PostRevision, Topic


class EditHistoryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        members = MemberGroup.objects.create(name="Members")
        mods = MemberGroup.objects.create(name="Mods", is_moderator=True)
        cls.forum = Forum.objects.create(name="Chat")
        ForumPermission.objects.create(forum=cls.forum, group=members, can_start_topics=True, can_reply=True)
        ForumPermission.objects.create(forum=cls.forum, group=mods, can_start_topics=True, can_reply=True)
        cls.alice = User.objects.create_user("alice", "a@example.com", "x", primary_group=members)
        cls.bob = User.objects.create_user("bob", "b@example.com", "x", primary_group=members)
        cls.mod = User.objects.create_user("mod", "m@example.com", "x", primary_group=mods)

    def setUp(self):
        self.topic = Topic.objects.create(forum=self.forum, title="Old title", author=self.alice)
        self.post = Post.objects.create(topic=self.topic, author=self.alice, is_first_post=True,
                                        content="<p>The quick brown fox</p>")

    def edit(self, user, content, title="Old title", reason=""):
        self.client.force_login(user)
        return self.client.post(f"/post/{self.post.pk}/edit/",
                                {"title": title, "content": content, "edit_reason": reason})

    def test_each_edit_keeps_the_text_it_replaced(self):
        self.edit(self.alice, "<p>The quick red fox</p>", reason="colour")
        self.edit(self.mod, "<p>The slow red fox</p>", title="New title")
        self.post.refresh_from_db()
        self.assertEqual(self.post.content, "<p>The slow red fox</p>")
        self.assertEqual((self.post.edited_by_name, self.post.edit_reason), ("mod", ""))
        first, second = self.post.revisions.all()
        self.assertEqual((first.content, first.edited_by, first.reason, first.title),
                         ("<p>The quick brown fox</p>", self.alice, "colour", "Old title"))
        self.assertEqual((second.content, second.edited_by_name, second.title),
                         ("<p>The quick red fox</p>", "mod", "Old title"))

    def test_saving_without_changes_adds_nothing(self):
        self.edit(self.alice, "<p>The quick brown fox</p>")
        self.post.refresh_from_db()
        self.assertIsNone(self.post.edited_at)
        self.assertFalse(PostRevision.objects.exists())

    def test_topic_shows_edited_note_and_history_link_to_author_and_mods_only(self):
        self.edit(self.alice, "<p>The quick red fox</p>", reason="colour")
        url = self.topic.get_absolute_url()
        history_url = f"/post/{self.post.pk}/history/"
        for user, sees_link in ((self.alice, True), (self.mod, True), (self.bob, False)):
            self.client.force_login(user)
            response = self.client.get(url)
            self.assertContains(response, "Edited ")
            self.assertContains(response, "by alice")
            self.assertContains(response, "colour")
            self.assertEqual(history_url in response.content.decode(), sees_link, user)

    def test_history_page_permissions_and_changes(self):
        self.edit(self.alice, "<p>The quick red fox</p>", reason="colour")
        url = f"/post/{self.post.pk}/history/"
        self.client.force_login(self.bob)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(self.alice)
        response = self.client.get(url)
        self.assertContains(response, "Current version")
        self.assertContains(response, "Original post")
        self.assertContains(response, "<del>brown</del><ins>red</ins>", html=False)
        self.assertNotContains(response, "Remove</button>")  # only moderators remove versions
        self.assertContains(self.client.get(url.replace("/history/", "/edit/")), "Reason for edit")

    def test_restore_and_remove(self):
        self.edit(self.alice, "<p>The quick red fox</p>")
        revision = self.post.revisions.get()
        action = f"/post/{self.post.pk}/history/{revision.pk}/"
        self.client.force_login(self.bob)
        self.assertEqual(self.client.post(action, {"action": "restore"}).status_code, 403)
        self.client.force_login(self.alice)
        self.assertEqual(self.client.post(action, {"action": "remove"}).status_code, 403)
        self.assertEqual(self.client.post(action, {"action": "delete"}).status_code, 403)
        self.client.post(action, {"action": "restore"})
        self.post.refresh_from_db()
        self.assertEqual(self.post.content, "<p>The quick brown fox</p>")
        self.assertEqual(self.post.edit_reason, "Restored an earlier version")
        self.assertEqual(self.post.revisions.count(), 2)
        # A moderator removes the text of a version; who edited it and when stay.
        self.client.force_login(self.mod)
        self.client.post(action, {"action": "delete"})
        revision.refresh_from_db()
        self.assertEqual((revision.content, revision.edited_by), ("", self.alice))
        response = self.client.get(f"/post/{self.post.pk}/history/")
        self.assertContains(response, "A moderator removed this version")
        self.assertNotContains(response, "quick brown fox</p>\n      </details>")
        self.assertEqual(self.client.post(action, {"action": "restore"}).status_code, 403)

    def test_hidden_post_history_is_moderators_only(self):
        self.edit(self.alice, "<p>The quick red fox</p>")
        Post.objects.filter(pk=self.post.pk).update(is_hidden=True)
        self.client.force_login(self.alice)
        self.assertEqual(self.client.get(f"/post/{self.post.pk}/history/").status_code, 404)
        self.client.force_login(self.mod)
        self.assertEqual(self.client.get(f"/post/{self.post.pk}/history/").status_code, 200)


class DiffTests(TestCase):
    def test_plain_text_and_diff(self):
        self.assertEqual(history.plain_text("<p>a &amp; b</p><p>c<br>d</p>"), "a & b\nc\nd")
        self.assertEqual(str(history.diff_html("<p>one two</p>", "<p>one <b>three</b></p>")),
                         "one <del>two</del><ins>three</ins>")
        self.assertIn("&lt;script&gt;", history.diff_html("<p>x</p>", "<p>&lt;script&gt;</p>"))
