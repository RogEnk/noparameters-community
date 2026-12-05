"""Members' personal data: erasing an account on request, and not keeping IP addresses forever.

Deleting a member on its own leaves their name behind, because posts, comments,
uploads and notifications keep a copy of it (so content by deleted members still
shows a name). ``erase_member`` blanks those copies and the IP addresses saved
with their content before deleting the account. What they wrote stays, under
``FORMER_MEMBER``, so topics still read in order.
"""

from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

FORMER_MEMBER = "Former member"
# IP addresses are saved with posts, messages and comments for moderators
# (spotting spammers, duplicate accounts). After this they are cleared.
KEEP_IP_DAYS = 90


def _name_copies():
    """(model, user field, name field) for every copy of a member's name."""
    from apps.chat.models import ChatMessage
    from apps.downloads.models import Comment as FileComment
    from apps.downloads.models import File
    from apps.forums.models import Mention, Post, Topic
    from apps.gallery.models import Comment as ImageComment
    from apps.gallery.models import Image
    from apps.notifications.models import Notification
    from apps.reports.models import Report, ReportEntry

    return [
        (Topic, "author", "author_name"),
        (Post, "author", "author_name"),
        (Mention, "by", "by_name"),
        (Notification, "actor", "actor_name"),
        (ChatMessage, "user", "username"),
        (File, "submitter", "submitter_name"),
        (FileComment, "author", "author_name"),
        (Image, "uploader", "uploader_name"),
        (ImageComment, "author", "author_name"),
        (Report, "content_author", "content_author_name"),
        (ReportEntry, "user", "user_name"),
    ]


def _ip_fields():
    """(model, user field, date field) for content saved with the poster's IP address."""
    from apps.downloads.models import Comment as FileComment
    from apps.forums.models import Post
    from apps.gallery.models import Comment as ImageComment
    from apps.messaging.models import Message

    return [
        (Post, "author", "created_at"),
        (Message, "author", "created_at"),
        (ImageComment, "author", "created_at"),
        (FileComment, "author", "created_at"),
    ]


def can_erase_self(user):
    """Staff delete their account through another administrator, so the site is never left without one."""
    return not (user.is_staff or user.is_superuser)


@transaction.atomic
def erase_member(user):
    """Delete ``user`` and the copies of their name and IP address kept with their content."""
    from apps.forums.models import Post, PostRevision

    for model, user_field, name_field in _name_copies():
        model.objects.filter(**{user_field: user}).update(**{name_field: FORMER_MEMBER})
    # "Edited by" keeps only the name, with no link to the member.
    Post.objects.filter(edited_by_name=user.username).update(edited_by_name=FORMER_MEMBER)
    PostRevision.objects.filter(Q(edited_by=user) | Q(edited_by_name=user.username)).update(
        edited_by_name=FORMER_MEMBER
    )
    for model, user_field, _ in _ip_fields():
        model.objects.filter(**{user_field: user}).exclude(ip_address=None).update(ip_address=None)
    avatar = user.avatar.name if user.avatar else ""
    storage = user.avatar.storage
    user.delete()
    if avatar:
        transaction.on_commit(lambda: storage.delete(avatar))


def prune_ip_addresses(now=None, days=KEEP_IP_DAYS):
    """Clear IP addresses saved more than ``days`` ago. Returns how many were cleared."""
    cutoff = (now or timezone.now()) - timedelta(days=days)
    cleared = 0
    for model, _, date_field in _ip_fields():
        cleared += model.objects.filter(**{f"{date_field}__lt": cutoff}).exclude(ip_address=None).update(
            ip_address=None
        )
    return cleared
