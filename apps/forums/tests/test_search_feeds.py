from datetime import datetime, timezone as dt_timezone

from django.test import TestCase, override_settings

from apps.accounts.models import MemberGroup, User
from apps.forums import services
from apps.forums.models import Forum, ForumPermission, Topic


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        guests = MemberGroup.objects.create(name="Guests", is_guest_group=True)
        members = MemberGroup.objects.create(name="Members")
        cls.forum = Forum.objects.create(name="Hangar", description="<p>Aircraft talk</p>")
        cls.sub = Forum.objects.create(name="Engines", parent=cls.forum)
        cls.other = Forum.objects.create(name="Lounge")
        cls.members_only = Forum.objects.create(name="Crew room")
        cls.secret = Forum.objects.create(name="Secret")
        for forum in (cls.forum, cls.sub, cls.other):
            ForumPermission.objects.create(forum=forum, group=guests)
            ForumPermission.objects.create(forum=forum, group=members, can_reply=True, can_start_topics=True)
        ForumPermission.objects.create(forum=cls.members_only, group=members, can_reply=True)
        cls.alice = User.objects.create_user("alice", "a@x.com", "x", primary_group=members)
        cls.bob = User.objects.create_user("Bob", "b@x.com", "x", primary_group=members)

    def setUp(self):
        self.t1 = services.create_topic(self.forum, self.alice, "Propeller care", "<p>Polish the propeller &amp; check bolts</p>")
        self.r1 = services.create_reply(self.t1, self.bob, "<p>Propeller wax works well</p>")
        self.t2 = services.create_topic(self.sub, self.bob, "Radial engines", "<p>Oil everywhere, propeller too</p>")
        self.t3 = services.create_topic(self.other, self.alice, "Weekend plans", "<p>Barbecue</p>")
        self.crew = services.create_topic(self.members_only, self.alice, "Crew propeller", "<p>members propeller</p>")
        self.hush = services.create_topic(self.secret, self.alice, "Secret propeller", "<p>secret propeller</p>")
        Topic.objects.filter(pk=self.t1.pk).update(created_at=datetime(2026, 1, 10, 12, tzinfo=dt_timezone.utc), reply_count=1, view_count=5)
        self.t1.posts.update(created_at=datetime(2026, 1, 10, 12, tzinfo=dt_timezone.utc))
        Topic.objects.filter(pk=self.t2.pk).update(view_count=50)


class SearchFilterTests(Base):
    def search(self, **params):
        return self.client.get("/search/", params)

    def titles(self, response):
        page = response.context["page"]
        if response.context["topics"]:
            return [t.title for t in page]
        return [p.topic.title for p in page]

    def test_empty_form_shows_no_results(self):
        response = self.search()
        self.assertIsNone(response.context["page"])

    def test_words_respect_permissions(self):
        self.assertCountEqual(self.titles(self.search(q="propeller")), ["Propeller care", "Propeller care", "Radial engines"])
        self.client.force_login(self.alice)
        self.assertIn("Crew propeller", self.titles(self.search(q="propeller")))
        self.assertNotIn("Secret propeller", self.titles(self.search(q="propeller")))

    def test_forum_includes_subforums(self):
        self.assertCountEqual(
            self.titles(self.search(q="propeller", forum=self.forum.pk, show="topics")),
            ["Propeller care", "Radial engines"],
        )
        self.assertEqual(self.titles(self.search(q="propeller", forum=self.sub.pk)), ["Radial engines"])

    def test_forum_choices_hide_unreadable_forums(self):
        response = self.search()
        choices = dict(response.context["form"].fields["forum"].choices)
        self.assertNotIn(str(self.secret.pk), choices)
        self.assertEqual(choices[str(self.sub.pk)], " Engines")
        # A forum the member can't read can't be picked by hand either.
        self.assertFalse(self.search(q="propeller", forum=self.secret.pk).context["form"].is_valid())

    def test_author_filter_without_words(self):
        self.assertEqual(self.titles(self.search(author="bob")), ["Radial engines", "Propeller care"])
        self.assertCountEqual(
            self.titles(self.search(author="alice, BOB", show="topics")),
            ["Propeller care", "Radial engines", "Weekend plans"],
        )
        self.assertEqual(self.titles(self.search(author="nobody")), [])

    def test_date_range(self):
        self.assertEqual(self.titles(self.search(q="propeller", before="2026-01-10")), ["Propeller care"] * 2)
        self.assertEqual(self.titles(self.search(q="propeller", after="2026-01-11")), ["Radial engines"])
        response = self.search(after="2026-02-01", before="2026-01-01")
        self.assertFalse(response.context["form"].is_valid())
        self.assertContains(response, "The end date is before the start date.")

    def test_titles_only(self):
        self.assertEqual(self.titles(self.search(q="propeller", titles_only="on")), ["Propeller care"])

    def test_topics_are_listed_once_and_sorted(self):
        self.assertEqual(self.titles(self.search(q="propeller", show="topics", sort="views")), ["Radial engines", "Propeller care"])
        self.assertEqual(self.titles(self.search(q="propeller", show="topics", sort="oldest")), ["Propeller care", "Radial engines"])
        self.assertEqual(self.titles(self.search(q="propeller", show="topics", sort="replies"))[0], "Propeller care")

    def test_pagination_keeps_filters(self):
        for n in range(26):
            services.create_reply(self.t3, self.alice, f"<p>barbecue {n}</p>")
        response = self.search(q="barbecue", author="alice")
        self.assertContains(response, "?q=barbecue&amp;author=alice&amp;page=2")

    def test_hidden_posts_are_not_found(self):
        self.r1.is_hidden = True
        self.r1.save()
        self.assertEqual(self.titles(self.search(q="wax")), [])


class FeedTests(Base):
    def test_latest_topics_feed_lists_guest_readable_topics(self):
        self.client.force_login(self.alice)  # signed in or not, feeds are what a guest sees
        response = self.client.get("/rss/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/rss+xml; charset=utf-8")
        body = response.content.decode()
        for title in ("Propeller care", "Radial engines", "Weekend plans"):
            self.assertIn(title, body)
        self.assertNotIn("Crew propeller", body)
        self.assertNotIn("Secret propeller", body)
        # Escaped once for HTML and once for XML: readers show "&".
        self.assertIn("Polish the propeller &amp;amp; check bolts", body)
        self.assertIn(f"http://testserver{self.t1.get_absolute_url()}", body)

    def test_hidden_topics_are_left_out(self):
        Topic.objects.filter(pk=self.t3.pk).update(is_hidden=True)
        self.assertNotIn("Weekend plans", self.client.get("/rss/").content.decode())

    def test_markup_in_posts_stays_text(self):
        self.t3.posts.update(content="<p>&lt;script&gt;alert(1)&lt;/script&gt;</p>")
        body = self.client.get("/rss/").content.decode()
        self.assertIn("&amp;lt;script&amp;gt;alert(1)", body)
        self.assertNotIn("&lt;script&gt;", body)

    def test_hidden_first_post_text_is_left_out(self):
        self.t3.posts.update(is_hidden=True)
        self.assertNotIn("Barbecue", self.client.get("/rss/").content.decode())

    def test_forum_feed_includes_subforums(self):
        body = self.client.get(f"/forum/{self.forum.pk}/rss/").content.decode()
        self.assertIn("Propeller care", body)
        self.assertIn("Radial engines", body)
        self.assertNotIn("Weekend plans", body)
        self.assertIn("<description>Aircraft talk</description>", body)

    def test_forum_feed_for_members_only_forum_is_404(self):
        self.client.force_login(self.alice)
        self.assertEqual(self.client.get(f"/forum/{self.members_only.pk}/rss/").status_code, 404)
        self.assertEqual(self.client.get("/forum/9999/rss/").status_code, 404)

    def test_feed_links_on_pages(self):
        self.assertContains(self.client.get("/"), 'type="application/rss+xml"')
        self.assertContains(self.client.get(self.forum.get_absolute_url()), f"/forum/{self.forum.pk}/rss/")
        self.client.force_login(self.alice)
        self.assertNotContains(self.client.get(self.members_only.get_absolute_url()), f"/forum/{self.members_only.pk}/rss/")


class SitemapTests(Base):
    def test_index_and_sections(self):
        index = self.client.get("/sitemap.xml").content.decode()
        for section in ("home", "forums", "topics"):
            self.assertIn(f"http://testserver/sitemap-{section}.xml", index)
        forums = self.client.get("/sitemap-forums.xml").content.decode()
        self.assertIn(self.forum.get_absolute_url(), forums)
        self.assertNotIn(self.members_only.get_absolute_url(), forums)
        topics = self.client.get("/sitemap-topics.xml").content.decode()
        self.assertIn(f"http://testserver{self.t1.get_absolute_url()}", topics)
        self.assertIn("<lastmod>", topics)
        self.assertNotIn(self.crew.get_absolute_url(), topics)
        self.assertNotIn(self.hush.get_absolute_url(), topics)

    def test_robots_txt_points_at_sitemap(self):
        body = self.client.get("/robots.txt").content.decode()
        self.assertIn("Sitemap: http://testserver/sitemap.xml", body)
        self.assertIn("Disallow: /search/", body)


@override_settings(ROOT_URLCONF="apps.pages.tests.prefix_urls", URL_PREFIX="forums/")
class PrefixTests(Base):
    def test_urls_use_the_prefix(self):
        index = self.client.get("/forums/sitemap.xml").content.decode()
        self.assertIn("http://testserver/forums/sitemap-topics.xml", index)
        self.assertIn(f"http://testserver/forums/topic/{self.t1.pk}-", self.client.get("/forums/rss/").content.decode())
        robots = self.client.get("/robots.txt").content.decode()
        self.assertIn("Sitemap: http://testserver/forums/sitemap.xml", robots)
        self.assertIn("Disallow: /forums/search/", robots)
