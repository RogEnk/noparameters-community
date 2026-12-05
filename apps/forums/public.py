"""What a visitor who is not signed in may see: used by the feeds and sitemap.

Feeds and the sitemap are the same for everyone (feed readers and search
engines don't sign in), so they only ever list guest-readable content.
"""

from django.contrib.auth.models import AnonymousUser

from . import permissions
from .models import Topic
from .unread import descendants


def guest_forums(action="read"):
    """Forums the guest group may ``action`` (``view`` or ``read``)."""
    return permissions.forums_where(AnonymousUser(), action)


def guest_topics(forum=None):
    """Visible topics in guest-readable forums (under ``forum`` when given)."""
    forums = guest_forums()
    if forum is not None:
        forums = forums.filter(pk__in=descendants(forum))
    return Topic.objects.filter(is_hidden=False, forum__in=forums)
