"""Forum search with filters: words, forum, author, dates, posts or topics, sort.

Only posts and topics the member may read are ever found.
"""

from datetime import datetime, time, timedelta

from django import forms
from django.db import connection
from django.db.models import Q
from django.utils import timezone

from . import permissions
from .models import Post, Topic
from .unread import descendants

POST_SORTS = {"newest": "-created_at", "oldest": "created_at"}
TOPIC_SORTS = {
    "newest": "-last_post_at",
    "oldest": "created_at",
    "replies": "-reply_count",
    "views": "-view_count",
}
MAX_AUTHORS = 10


def forum_choices(user):
    """Readable forums in board order, subforums indented under their parent."""
    forums = list(permissions.forums_where(user, "view").order_by("sort_order", "name"))
    by_parent = {}
    for forum in forums:
        by_parent.setdefault(forum.parent_id, []).append(forum)
    known = {forum.pk for forum in forums}
    choices = [("", "All forums")]

    def walk(parent_id, depth):
        for forum in by_parent.get(parent_id, []):
            choices.append((str(forum.pk), " " * depth + forum.name))
            walk(forum.pk, depth + 1)

    # Start at forums whose parent the member can't see (normally the top level).
    for parent_id in by_parent:
        if parent_id is None or parent_id not in known:
            walk(parent_id, 0)
    return choices


class SearchForm(forms.Form):
    q = forms.CharField(required=False, max_length=200, label="Words")
    forum = forms.ChoiceField(required=False, label="Forum")
    author = forms.CharField(
        required=False, max_length=500, label="Posted by",
        help_text="One or more member names, separated by commas.",
    )
    after = forms.DateField(required=False, label="From", widget=forms.DateInput(attrs={"type": "date"}))
    before = forms.DateField(required=False, label="To", widget=forms.DateInput(attrs={"type": "date"}))
    show = forms.ChoiceField(
        required=False, label="Show",
        choices=[("posts", "Posts"), ("topics", "Topics")],
    )
    titles_only = forms.BooleanField(required=False, label="Search topic titles only")
    sort = forms.ChoiceField(
        required=False, label="Sort by",
        choices=[
            ("newest", "Newest first"),
            ("oldest", "Oldest first"),
            ("replies", "Most replies (topics)"),
            ("views", "Most views (topics)"),
        ],
    )

    def __init__(self, data, user):
        super().__init__(data)
        self.user = user
        self.fields["forum"].choices = forum_choices(user)

    def clean_q(self):
        return self.cleaned_data["q"].strip()

    def clean_author(self):
        names = [n.strip() for n in self.cleaned_data["author"].split(",")]
        return [n for n in names if n][:MAX_AUTHORS]

    def clean(self):
        data = super().clean()
        after, before = data.get("after"), data.get("before")
        if after and before and after > before:
            self.add_error("before", "The end date is before the start date.")
        return data

    @property
    def has_criteria(self):
        """True when there's something to search for (an empty form shows no results)."""
        if not self.is_valid():
            return False
        data = self.cleaned_data
        return any(data.get(k) for k in ("q", "forum", "author", "after", "before"))

    @property
    def wants_topics(self):
        return self.cleaned_data.get("show") == "topics"

    def results(self):
        """A Post or Topic queryset, depending on ``show``."""
        data = self.cleaned_data
        forums = permissions.forums_where(self.user, "read")
        if data.get("forum"):
            forums = forums.filter(pk__in=descendants_of(data["forum"]))
        posts = Post.objects.filter(is_hidden=False, topic__is_hidden=False, topic__forum__in=forums)
        if data["author"]:
            match = Q()
            for name in data["author"]:
                match |= Q(author__username__iexact=name) | Q(author__isnull=True, author_name__iexact=name)
            posts = posts.filter(match)
        zone = timezone.get_current_timezone()
        if data.get("after"):
            posts = posts.filter(created_at__gte=datetime.combine(data["after"], time.min, zone))
        if data.get("before"):
            end = data["before"] + timedelta(days=1)
            posts = posts.filter(created_at__lt=datetime.combine(end, time.min, zone))
        if data["q"]:
            posts = posts.filter(words_match(data["q"], data["titles_only"]))
        sort = data.get("sort") or "newest"
        if self.wants_topics:
            topics = Topic.objects.filter(pk__in=posts.values("topic_id"))
            return topics.select_related("forum", "author").order_by(TOPIC_SORTS[sort], "-pk")
        order = POST_SORTS.get(sort) or ("-topic__" + TOPIC_SORTS[sort][1:])
        return posts.select_related("topic", "topic__forum", "author").order_by(order, "-created_at", "-pk")


def descendants_of(forum_pk):
    from .models import Forum

    forum = Forum.objects.filter(pk=forum_pk).first()
    return descendants(forum) if forum else []


def words_match(query, titles_only=False):
    """A filter on posts: the words in the text, or in the topic title (first posts)."""
    # Each match is found on its own (so Postgres can use the full-text index)
    # and then combined by id.
    title_ids = (
        Post.objects.filter(is_first_post=True, topic__title__icontains=query)
        .order_by().values("pk")
    )
    if titles_only:
        return Q(pk__in=title_ids)
    if connection.vendor == "postgresql":
        from django.contrib.postgres.search import SearchQuery, SearchVector

        # Uses the GIN index created in migration 0002_post_search_index.
        content_ids = Post.objects.annotate(
            search=SearchVector("content", config="english")
        ).filter(
            search=SearchQuery(query, config="english", search_type="websearch")
        ).order_by().values("pk")
    else:
        content_ids = Post.objects.filter(content__icontains=query).values("pk")
    return Q(pk__in=content_ids) | Q(pk__in=title_ids)
