"""@mentions: a pop-up for the member someone named, in a post or the chatbox.

In a post a mention is a link to the member's profile whose text starts with @
(static/js/mentions.js makes them). In the chatbox it is the text "@Name",
found by apps/chat/mentions.py. Pop-ups only, no emails.
"""
import logging
import re
from datetime import timedelta

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.ignoring.services import owners_ignoring
from apps.notifications.services import notify

from . import permissions
from .consumers import user_group
from .models import Mention

MAX_PER_POST = 10  # members notified from one post or chat line
MISSED_SHOWN = 4  # missed mentions popped up on the next visit
MISSED_FOR = timedelta(days=30)

log = logging.getLogger(__name__)


def _mention_re():
    prefix = reverse("accounts:profile_short", args=[0])[: -len("0/")]
    return re.compile(r'<a href="' + re.escape(prefix) + r'(\d+)[-/][^"]*"[^>]*>@')


def mentioned_ids(html):
    """Member ids mentioned in a post's HTML, in order, without repeats."""
    ids = []
    for match in _mention_re().finditer(html or ""):
        pk = int(match.group(1))
        if pk not in ids:
            ids.append(pk)
    return ids[:MAX_PER_POST]


def as_notification(mention):
    return {"type": "mention", "username": mention.by_name, "where": mention.where, "url": mention.url}


def _pop_up(mention):
    layer = get_channel_layer()
    if layer is None:
        return
    try:
        async_to_sync(layer.group_send)(
            user_group(mention.user_id), {"type": "notify", "notification": as_notification(mention)}
        )
    except Exception:  # a pop-up is never worth failing the post over
        log.warning("Could not send mention notification", exc_info=True)


def notify_post(post):
    """Pop up for members newly mentioned in ``post`` who can read it. Safe to call after an edit."""
    if post.is_hidden or post.topic.is_hidden or not post.author_id:
        return
    ids = set(mentioned_ids(post.content)) - {post.author_id}
    ids -= set(Mention.objects.filter(post=post).values_list("user_id", flat=True))
    ids -= owners_ignoring(post.author, "mentions", ids)
    if not ids:
        return
    for user in User.objects.filter(pk__in=ids, is_active=True):
        if not permissions.can(user, "read", post.topic.forum):
            continue
        mention = Mention.objects.create(
            user=user, by_id=post.author_id, by_name=post.author.username, post=post,
            where=post.topic.title, url=post.get_absolute_url(),
        )
        _pop_up(mention)
        _bell(mention, post.author)


def _bell(mention, by):
    notify(mention.user_id, "mention", "mentioned you in", mention.url, where=mention.where, actor=by)


def notify_chat(author, mentions):
    """Pop up for members mentioned in a chatbox line ([{"id", ...}] from find_mentions)."""
    url = reverse("forums:index") + "#chatbox"
    mentions = mentions[:MAX_PER_POST]
    ignoring = owners_ignoring(author, "mentions", [found["id"] for found in mentions])
    for found in mentions:
        if found["id"] == author.pk or found["id"] in ignoring:
            continue
        mention = Mention.objects.create(
            user_id=found["id"], by=author, by_name=author.username, where="the chatbox", url=url,
        )
        _pop_up(mention)
        _bell(mention, author)


def mark_seen(user_id):
    Mention.objects.filter(user_id=user_id, seen=False).update(seen=True)


def missed(user):
    """Mentions not yet popped up, newest last; marks them seen.

    Returns (notifications, how many more there were).
    """
    rows = list(
        Mention.objects.filter(user=user, seen=False, created_at__gte=timezone.now() - MISSED_FOR)
        .order_by("-created_at", "-pk")
    )
    if not rows:
        return [], 0
    Mention.objects.filter(pk__in=[m.pk for m in rows]).update(seen=True)
    shown = [as_notification(m) for m in rows[:MISSED_SHOWN]]
    return shown[::-1], max(len(rows) - MISSED_SHOWN, 0)
