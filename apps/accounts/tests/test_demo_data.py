import io
import shutil
import tempfile

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from apps.accounts.models import User
from apps.chat.models import ChatMessage
from apps.downloads.models import File
from apps.forums.models import Forum, Post, Topic
from apps.gallery.models import Image
from apps.messaging.models import Conversation
from apps.polls.models import Poll
from apps.reports.models import Report


class DemoDataTests(TestCase):
    def setUp(self):
        from apps.pages import site_settings

        site_settings.clear_cache()  # a cached settings row from an earlier test would hold demo posts
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)

    def test_fills_an_empty_forum(self):
        with override_settings(MEDIA_ROOT=self.media):
            call_command("demo_data", stdout=io.StringIO())
        self.assertEqual(User.objects.count(), 9)  # with Contrail, a new member whose posts wait for approval
        self.assertTrue(User.objects.get(username="Bluebird").check_password("demo"))
        self.assertGreater(Topic.objects.count(), 5)
        self.assertGreater(Image.objects.count(), 10)
        self.assertEqual(File.objects.filter(is_approved=False).count(), 1)
        self.assertEqual(self.client.get("/").status_code, 200)
        # The staff-only forum is hidden from visitors.
        self.assertNotContains(self.client.get("/"), "Moderators&#x27; lounge")
        # A poll with votes, a quoted reply and two reports for the screenshots.
        poll = Poll.objects.get(topic__title="Next group flight: pick a night")
        self.assertEqual(poll.voters.count(), 6)
        self.assertTrue(Post.objects.filter(content__contains="data-ipsquote-username").exists())
        self.assertEqual(Report.objects.filter(status=Report.OPEN).count(), 2)
        # Moderation: two held posts, a warning and a forum moderator.
        from apps.moderation.models import ForumModerator, PendingPost, Warning

        self.assertEqual(PendingPost.objects.count(), 2)
        self.assertEqual(Warning.objects.count(), 1)
        self.assertTrue(ForumModerator.objects.filter(user__username="Pathfinder").exists())

    def test_expanded_demo_shows_local_gallery_media_and_video(self):
        with override_settings(MEDIA_ROOT=self.media):
            call_command("demo_data", stdout=io.StringIO())
            picture = Image.objects.get(title="Sunset over the bay")
            self.assertTrue(picture.file.storage.exists(picture.file.name))
            topic = Topic.objects.get(title="Share a favorite flight screenshot")
            response = self.client.get(topic.get_absolute_url())
            self.assertContains(response, picture.file.url)
            self.assertContains(response, picture.get_absolute_url())
            video = Topic.objects.get(title="NASA video: how helicopters fly")
            self.assertContains(self.client.get(video.get_absolute_url()), 'data-yt="vmQbdM-pY94"')
            self.assertTrue(Post.objects.filter(topic=video, is_first_post=False).exists())
            self.assertTrue(ChatMessage.objects.filter(content__contains="uHiIsA7J8HI").exists())
            self.assertTrue(Conversation.objects.filter(title="Scenic route", messages__content__contains="lake").exists())

    def test_refuses_a_forum_with_content(self):
        Forum.objects.create(name="Existing")
        with self.assertRaises(CommandError):
            call_command("demo_data", stdout=io.StringIO())
