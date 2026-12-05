"""Telling members about new private messages: live pop-ups and emails.

Each member picks how new messages are emailed (``User.message_emails``):
immediately, in a daily or weekly digest, or never. This reuses the topic
follow machinery (``apps.forums.subscriptions``): the same TOPIC_EMAILS guard,
digest times and hourly digest job.

A new message also pops up live on every page the recipient has open. When one
of those pages is in view right then, the pop-up has reached them, so the
immediate email is skipped. As with topics, after one immediate email no more
are sent for that conversation until the member has read it.
"""

import logging
from datetime import timedelta

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.contrib.auth import get_user_model
from django.core import signing
from django.db.models import F, Q
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from apps.forums import subscriptions
from apps.forums.consumers import user_group
from apps.ignoring.services import ignored_ids, owners_ignoring
from apps.notifications import services as bell
from apps.pages import site_settings

from .models import Message, Participant

log = logging.getLogger(__name__)

IMMEDIATE, DAILY, WEEKLY, OFF = "immediate", "daily", "weekly", "off"
TOKEN_SALT = "apps.messaging.notifications.unsubscribe"
# A page counts as in view for this long after its last "I'm in view" ping
# (notify.js pings every minute while the page is in view).
IN_VIEW_FOR = timedelta(seconds=90)
MISSED_SHOWN = 3  # conversations with missed messages popped up on the next visit
DIGEST_MESSAGES_PER_CONVERSATION = 5


# Settings and unsubscribe links -------------------------------------------

def set_frequency(user, frequency):
    if frequency not in dict(get_user_model().MESSAGE_EMAILS):
        raise ValueError(f"Unknown frequency: {frequency}")
    user.message_emails = frequency
    # A digest starts from now, not from messages already emailed one by one.
    user.message_digest_sent_at = timezone.now()
    user.save(update_fields=["message_emails", "message_digest_sent_at"])


def unsubscribe_token(user):
    return signing.dumps(["messages", user.pk], salt=TOKEN_SALT, compress=True)


def read_token(token):
    """The member an unsubscribe link is for, or None if the link is bad."""
    try:
        data = signing.loads(token, salt=TOKEN_SALT)
    except signing.BadSignature:
        return None
    if data[:1] == ["messages"] and len(data) == 2:
        return get_user_model().objects.filter(pk=data[1]).first()
    return None


def _links(user):
    unsubscribe_url = subscriptions.absolute(reverse("messaging:unsubscribe", args=[unsubscribe_token(user)]))
    return {
        "user": user,
        "SITE_NAME": site_settings.get().SITE_NAME,
        "manage_url": subscriptions.absolute(reverse("messaging:inbox")),
        "unsubscribe_url": unsubscribe_url,
    }


def can_receive(user):
    return subscriptions.may_email(user) and user.can_use_messages


def bell_key(convo):
    return f"convo:{convo.pk}"


# Live pop-ups -------------------------------------------------------------

def as_notification(message):
    convo = message.conversation
    return {
        "type": "message",
        "username": message.author.username if message.author else "Someone",
        "title": convo.title,
        "excerpt": subscriptions.excerpt(message.content, 120),
        "url": f"{reverse('messaging:conversation', args=[convo.pk])}?page=last#message-{message.pk}",
    }


def mark_in_view(user_id, in_view=True):
    get_user_model().objects.filter(pk=user_id).update(page_in_view_at=timezone.now() if in_view else None)


def mark_seen(user_id):
    get_user_model().objects.filter(pk=user_id).update(messages_seen_at=timezone.now())


def page_in_view(user, now=None):
    seen = user.page_in_view_at
    return seen is not None and seen >= (now or timezone.now()) - IN_VIEW_FOR


def _pop_up(user_id, notification):
    layer = get_channel_layer()
    if layer is None:
        return
    try:
        async_to_sync(layer.group_send)(user_group(user_id), {"type": "notify", "notification": notification})
    except Exception:  # a pop-up is never worth failing the message over
        log.warning("Could not send message notification", exc_info=True)


def missed(user):
    """Conversations with unread messages since the member's last pop-up, newest last;
    marks them seen.

    Returns (notifications, how many more conversations there were).
    """
    now = timezone.now()
    since = user.messages_seen_at
    get_user_model().objects.filter(pk=user.pk).update(messages_seen_at=now)
    user.messages_seen_at = now
    if since is None:  # first visit since this feature: don't replay old messages
        return [], 0
    rows = (
        # One filter() call, so every condition is about the member's own participant row.
        Message.objects.filter(
            Q(conversation__participant__last_read_at__isnull=True)
            | Q(conversation__participant__last_read_at__lt=F("created_at")),
            conversation__participant__user=user, conversation__participant__has_left=False,
            created_at__gt=since, created_at__lte=now,
        )
        .exclude(author=user)
        .exclude(author_id__in=ignored_ids(user, "messages"))
        .select_related("author", "conversation")
        .order_by("-created_at", "-pk")
    )
    # One pop-up per conversation, for its newest message.
    latest = {}
    for message in rows.iterator():
        latest.setdefault(message.conversation_id, message)
    newest = list(latest.values())
    shown = [{**as_notification(m), "missed": True} for m in newest[:MISSED_SHOWN]]
    return shown[::-1], max(len(newest) - MISSED_SHOWN, 0)


# New messages -------------------------------------------------------------

def notify_message(message):
    """Pop up the new message for everyone else in the conversation, and email it to
    those who want it right away and aren't looking at the site."""
    convo = message.conversation
    recipients = (
        Participant.objects.filter(conversation=convo, has_left=False)
        .exclude(user_id=message.author_id)
        .select_related("user")
    )
    notification = as_notification(message)
    now = timezone.now()
    sending = subscriptions.sending_emails()
    emails, emailed = [], []
    recipients = list(recipients)
    # Members ignoring the author's messages aren't told about them.
    ignoring = owners_ignoring(message.author, "messages", [p.user_id for p in recipients])
    for participant in recipients:
        if participant.user_id in ignoring:
            continue
        user = participant.user
        _pop_up(user.pk, notification)
        bell.notify(
            user, "message", "sent you a message:", notification["url"],
            where=convo.title, actor=message.author, key=bell_key(convo),
        )
        if not sending or user.message_emails != IMMEDIATE or not can_receive(user):
            continue
        if page_in_view(user, now):
            continue  # the pop-up reached them
        last = participant.last_emailed_at
        if last is not None and (participant.last_read_at is None or participant.last_read_at < last):
            continue  # already emailed about this conversation; waiting for them to read it
        context = {
            **_links(user),
            "convo": convo,
            "message": message,
            "author_name": notification["username"],
            "excerpt": subscriptions.excerpt(message.content, 1000),
            "message_url": subscriptions.absolute(notification["url"]),
        }
        emails.append(subscriptions.build_email(
            user,
            render_to_string("messaging/email/message_subject.txt", context),
            render_to_string("messaging/email/message.txt", context),
            context["unsubscribe_url"],
        ))
        emailed.append(participant.pk)
    if subscriptions.send_emails(emails):
        Participant.objects.filter(pk__in=emailed).update(last_emailed_at=now)
        return len(emailed)
    return 0


# Digests ------------------------------------------------------------------

def send_digests(frequency, now=None, report=log.info):
    """Send every message digest of ``frequency`` that is due. Returns how many emails went."""
    now = now or timezone.now()
    due_since = subscriptions.last_digest_time(frequency, now)
    users = list(
        get_user_model().objects.filter(message_emails=frequency)
        .filter(Q(message_digest_sent_at__isnull=True) | Q(message_digest_sent_at__lt=due_since))
    )
    if not users:
        report(f"{frequency} message digests: none due")
        return 0
    sending = subscriptions.sending_emails()
    emails = 0
    for user in users:
        items = _digest_items(user, now) if sending and can_receive(user) else []
        if items:
            context = {
                **_links(user),
                "frequency": frequency,
                "items": items,
                "message_count": sum(item["count"] for item in items),
            }
            email = subscriptions.build_email(
                user,
                render_to_string("messaging/email/digest_subject.txt", context),
                render_to_string("messaging/email/digest.txt", context),
                context["unsubscribe_url"],
            )
            if not subscriptions.send_emails([email]):
                continue  # try again next run
            emails += 1
        # Nothing new, or sent: either way these messages are done with.
        get_user_model().objects.filter(pk=user.pk).update(message_digest_sent_at=now)
    report(f"{frequency} message digests: sent {emails} email(s) to {len(users)} member(s) due")
    return emails


def _digest_items(user, now):
    """Unread messages since the last digest, grouped by conversation."""
    since = user.message_digest_sent_at
    if since is None:  # first digest: the last period only, not years of history
        since = now - (timedelta(days=7) if user.message_emails == WEEKLY else timedelta(days=1))
    items = []
    participants = (
        Participant.objects.filter(user=user, has_left=False, conversation__last_message_at__gt=since)
        .select_related("conversation")
        .order_by("-conversation__last_message_at")
    )
    for participant in participants:
        convo = participant.conversation
        start = max(since, participant.last_read_at) if participant.last_read_at else since
        messages = (
            convo.messages.filter(created_at__gt=start, created_at__lte=now)
            .exclude(author=user)
            .exclude(author_id__in=ignored_ids(user, "messages"))
            .select_related("author")
            .order_by("created_at", "pk")
        )
        count = messages.count()
        if not count:
            continue
        shown = list(messages[:DIGEST_MESSAGES_PER_CONVERSATION])
        for message in shown:
            message.excerpt = subscriptions.excerpt(message.content, 300)
        items.append({
            "convo": convo,
            "count": count,
            "messages": shown,
            "more": count - len(shown),
            "url": subscriptions.absolute(f"{reverse('messaging:conversation', args=[convo.pk])}?page=last"),
        })
    return items
