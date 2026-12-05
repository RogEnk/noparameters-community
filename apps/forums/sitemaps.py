"""sitemap.xml for search engines: the forum index, forums and topics a guest may see.

The sitemap lives under the forum's address (``/forums/sitemap.xml`` when the
forum has a URL prefix), so it only lists forum pages: a sitemap may only
name pages at or below its own folder.
"""

from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from .public import guest_forums, guest_topics


class ForumIndexSitemap(Sitemap):
    changefreq = "hourly"
    priority = 1.0

    def items(self):
        return ["forums:index"]

    def location(self, item):
        return reverse(item)


class ForumSitemap(Sitemap):
    changefreq = "daily"
    priority = 0.6

    def items(self):
        return guest_forums("view").order_by("pk").only("pk", "slug")


class TopicSitemap(Sitemap):
    changefreq = "weekly"
    priority = 0.5
    limit = 10000

    def items(self):
        return guest_topics().order_by("pk").only("pk", "slug", "last_post_at")

    def lastmod(self, topic):
        return topic.last_post_at


SITEMAPS = {"home": ForumIndexSitemap, "forums": ForumSitemap, "topics": TopicSitemap}
