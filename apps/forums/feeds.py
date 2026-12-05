"""RSS feeds of new topics: the whole forum, and one per forum.

Only guest-readable topics are listed, whoever asks (see ``public.py``).
"""

import html

from django.contrib.syndication.views import Feed
from django.db.models import OuterRef, Subquery
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils.feedgenerator import Rss201rev2Feed
from django.utils.html import escape, strip_tags
from django.utils.text import Truncator

from apps.pages import site_settings

from .models import Forum, Post
from .public import guest_forums, guest_topics

FEED_ITEMS = 20
SUMMARY_WORDS = 60


def site_name():
    return site_settings.get().SITE_NAME or "Forums"


class LatestTopicsFeed(Feed):
    feed_type = Rss201rev2Feed

    def title(self):
        return f"{site_name()}: latest topics"

    def description(self):
        return f"New topics on {site_name()}."

    def link(self):
        return reverse("forums:index")

    def topics(self, forum=None):
        first_post = Post.objects.filter(topic=OuterRef("pk"), is_first_post=True, is_hidden=False)
        return (
            guest_topics(forum)
            .select_related("forum", "author")
            .annotate(first_content=Subquery(first_post.values("content")[:1]))
            .order_by("-created_at")[:FEED_ITEMS]
        )

    def items(self):
        return self.topics()

    def item_title(self, topic):
        return topic.title

    def item_description(self, topic):
        # A space before each tag keeps words in separate paragraphs apart.
        text = html.unescape(strip_tags((topic.first_content or "").replace("<", " <")))
        # Feed readers show the description as HTML, so it goes out escaped.
        return escape(Truncator(" ".join(text.split())).words(SUMMARY_WORDS))

    def item_link(self, topic):
        return topic.get_absolute_url()

    def item_author_name(self, topic):
        return topic.author.username if topic.author else topic.author_name

    def item_pubdate(self, topic):
        return topic.created_at

    def item_updateddate(self, topic):
        return topic.last_post_at

    def item_categories(self, topic):
        return [topic.forum.name]


class ForumFeed(LatestTopicsFeed):
    """New topics in one forum and its subforums."""

    def get_object(self, request, pk):
        forum = get_object_or_404(Forum, pk=pk)
        if not guest_forums("view").filter(pk=forum.pk).exists():
            raise Http404
        return forum

    def title(self, forum):
        return f"{site_name()}: {forum.name}"

    def description(self, forum):
        return strip_tags(forum.description) or f"New topics in {forum.name}."

    def link(self, forum):
        return forum.get_absolute_url()

    def items(self, forum):
        return self.topics(forum)
