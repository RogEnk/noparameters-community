"""Filing reports, alerting moderators, and moderators acting on reports."""

import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from django.utils.html import strip_tags
from django.utils.text import Truncator

from apps.accounts.models import User
from apps.chat.models import ChatMessage
from apps.forums import permissions
from apps.forums import services as forum_services
from apps.forums.consumers import user_group
from apps.forums.models import Post
from apps.messaging.models import Message, Participant
from apps.notifications import services as bell

from .models import Report, ReportEntry

log = logging.getLogger(__name__)


# Finding what is reported ---------------------------------------------------

def reportable_item(user, kind, pk):
    """The item ``user`` wants to report, if they can see it, else Http404."""
    if kind == Report.POST:
        post = Post.objects.select_related("topic__forum", "author").filter(pk=pk).first()
        if (post is None or post.is_hidden or post.topic.is_hidden
                or not permissions.can(user, "read", post.topic.forum)):
            raise Http404
        return post
    if kind == Report.MESSAGE:
        message = Message.objects.select_related("conversation", "author").filter(pk=pk).first()
        if message is None or not Participant.objects.filter(
            conversation_id=message.conversation_id, user=user,
        ).exists():
            raise Http404
        return message
    if kind == Report.CHAT:
        line = ChatMessage.objects.select_related("user").filter(pk=pk, is_deleted=False).first()
        if line is None:
            raise Http404
        return line
    raise Http404


def describe(kind, item):
    """(author, author name, where, snapshot) for a reported item."""
    if kind == Report.POST:
        return item.author, item.author_name, item.topic.title, item.content
    if kind == Report.MESSAGE:
        name = item.author.username if item.author else ""
        return item.author, name, item.conversation.title, item.content
    return item.user, item.username, "the chatbox", item.content


def author_of(kind, item):
    return describe(kind, item)[0]


def open_report_for(kind, item):
    field = {Report.POST: "post", Report.MESSAGE: "message", Report.CHAT: "chat_message"}[kind]
    return Report.objects.filter(kind=kind, status=Report.OPEN, **{field: item}).first()


def already_reported(user, kind, item):
    report = open_report_for(kind, item)
    return bool(report and report.entries.filter(kind=ReportEntry.REPORT, user=user).exists())


# Filing ----------------------------------------------------------------------

@transaction.atomic
def file_report(user, kind, item, reason, text=""):
    """Add ``user``'s report of ``item``. Returns (report, is_new_report)."""
    now = timezone.now()
    report = open_report_for(kind, item)
    created = report is None
    if created:
        author, author_name, where, snapshot = describe(kind, item)
        field = {Report.POST: "post", Report.MESSAGE: "message", Report.CHAT: "chat_message"}[kind]
        report = Report.objects.create(
            kind=kind, content_author=author, content_author_name=author_name,
            where=where[:255], snapshot=snapshot, created_at=now, updated_at=now, **{field: item},
        )
    else:
        Report.objects.filter(pk=report.pk).update(updated_at=now)
    ReportEntry.objects.create(
        report=report, kind=ReportEntry.REPORT, user=user, reason=reason, text=text.strip(), created_at=now,
    )
    transaction.on_commit(lambda: notify_moderators(report, user, reason))
    return report, created


# Moderators ------------------------------------------------------------------

def moderators():
    """Active members who may work the report queue (see ``User.is_forum_moderator``)."""
    return User.objects.filter(is_active=True).filter(
        Q(is_superuser=True)
        | Q(primary_group__is_moderator=True) | Q(primary_group__is_admin=True)
        | Q(secondary_groups__is_moderator=True) | Q(secondary_groups__is_admin=True)
    ).distinct()


def visible_reports(user):
    """Reports ``user`` may work: all of them for global moderators, and for
    forum moderators the reports of posts in the forums they moderate."""
    if user.is_forum_moderator:
        return Report.objects.all()
    return Report.objects.filter(
        kind=Report.POST, post__topic__forum_id__in=permissions.moderated_forum_ids(user),
    )


def open_count(user=None):
    reports = Report.objects.all() if user is None else visible_reports(user)
    return reports.filter(status=Report.OPEN).count()


def as_notification(report, reporter, reason):
    return {
        "type": "report",
        "username": reporter.username,
        "what": report.get_kind_display().lower(),
        "where": report.where,
        "reason": dict(ReportEntry.REASONS).get(reason, ""),
        "url": report.get_absolute_url(),
    }


def notify_moderators(report, reporter, reason):
    """Pop up "X reported a post" on every page moderators have open. Best effort.

    Moderators who are away see the count beside Reports in the header on their next visit.
    """
    layer = get_channel_layer()
    notification = as_notification(report, reporter, reason)
    text = f"reported a {notification['what']}" + (" in" if report.where else "")
    mod_ids = set(moderators().values_list("pk", flat=True))
    if report.kind == Report.POST and report.post_id:
        # The forum's own moderators too.
        from apps.moderation.approval import moderators_of

        mod_ids |= moderators_of(report.post.topic.forum_id)
    for mod_id in sorted(mod_ids - {reporter.pk}):
        if layer is not None:
            try:
                async_to_sync(layer.group_send)(user_group(mod_id), {"type": "notify", "notification": notification})
            except Exception:  # a pop-up is never worth failing the report over
                log.warning("Could not send report notification", exc_info=True)
        # And a line in the bell; more reports of the same thing add to it while it's unread.
        bell.notify(
            mod_id, "report", text, notification["url"], where=report.where, actor=reporter,
            key=f"report:{report.pk}",
        )


# Moderator actions -----------------------------------------------------------

ACTIONS = {
    "dismiss": "Closed with no action",
    "hide": "Hid the content",
    "delete": "Deleted the content",
    "reopen": "Reopened the report",
    "close": "Closed the report",
    "comment": "",
}


def available_actions(report):
    """The buttons a moderator gets on a report."""
    if not report.is_open:
        return ["reopen"]
    actions = ["dismiss"]
    if report.item_exists:
        if report.kind == Report.POST and not report.post.is_hidden and not report.post.topic.is_hidden:
            actions.append("hide")
        actions.append("delete")
    actions.append("close")
    return actions


@transaction.atomic
def act(report, moderator, action, text=""):
    """Apply a moderator's action to a report and its item, and log it on the report."""
    text = text.strip()
    if action == "comment":
        if not text:
            raise ValueError("Write a comment first.")
        ReportEntry.objects.create(report=report, kind=ReportEntry.COMMENT, user=moderator, text=text)
        Report.objects.filter(pk=report.pk).update(updated_at=timezone.now())
        return
    if action not in available_actions(report):
        raise ValueError("That can't be done to this report now.")
    note = ACTIONS[action]
    # Hiding or deleting a topic's first post takes the whole topic with it:
    # note which other open reports are about posts in that topic.
    same_topic = []
    if action in ("hide", "delete") and report.kind == Report.POST and report.post.is_first_post:
        same_topic = list(Report.objects.filter(
            kind=Report.POST, status=Report.OPEN, post__topic_id=report.post.topic_id,
        ).exclude(pk=report.pk))
    if action == "hide":
        note = hide_post(report.post)
    elif action == "delete":
        note = delete_item(report)
    now = timezone.now()
    if action == "reopen":
        report.status, report.closed_by, report.closed_at = Report.OPEN, None, None
    else:
        report.status, report.closed_by, report.closed_at = Report.CLOSED, moderator, now
    report.updated_at = now
    # update(), not save(): the reported item may have just been deleted.
    Report.objects.filter(pk=report.pk).update(
        status=report.status, closed_by=report.closed_by, closed_at=report.closed_at, updated_at=now,
    )
    ReportEntry.objects.create(
        report=report, kind=ReportEntry.ACTION, user=moderator, text=note + (f": {text}" if text else ""),
    )
    for other in same_topic:
        other.refresh_from_db()
        act(other, moderator, "close", f"{note}, from report #{report.pk}")


def hide_post(post):
    if post.is_first_post:
        forum_services.moderate_topic(post.topic, "hide")
        return "Hid the whole topic (it was the first post)"
    forum_services.moderate_post(post, "hide")
    return "Hid the post"


def delete_item(report):
    if report.kind == Report.POST:
        post = report.post
        if post.is_first_post:
            forum_services.moderate_topic(post.topic, "delete")
            return "Deleted the whole topic (it was the first post)"
        forum_services.moderate_post(post, "delete")
        return "Deleted the post"
    if report.kind == Report.MESSAGE:
        report.message.delete()
        return "Deleted the private message"
    line = report.chat_message
    ChatMessage.objects.filter(pk=line.pk).update(is_deleted=True)
    transaction.on_commit(lambda: remove_from_chatbox(line.pk))
    return "Deleted the chat message"


def remove_from_chatbox(line_id):
    """Take a deleted line out of every open chatbox, as the chat's own Delete does."""
    layer = get_channel_layer()
    if layer is None:
        return
    try:
        from apps.chat.consumers import GROUP

        async_to_sync(layer.group_send)(GROUP, {"type": "chat.deleted", "id": line_id})
    except Exception:
        log.warning("Could not remove chat message from open chatboxes", exc_info=True)


def excerpt(report, length=160):
    return Truncator(strip_tags(report.snapshot)).chars(length)
