"""Warning members, suspending them, and lifting warnings again.

A suspended member can still sign in and read, but can't post, reply, chat,
send messages, react or upload anywhere until the suspension ends
(``SuspensionMiddleware`` and the chatbox check ``suspended_until()``).
"""

import logging
from datetime import timedelta

from django.db import transaction
from django.db.models import Max, Sum
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from apps.forums import permissions
from apps.notifications import services as bell
from apps.pages import site_settings

from .models import INDEFINITE, Warning

log = logging.getLogger(__name__)


def can_be_warned(member):
    """Staff and moderators (of any forum) can't be warned: change their groups or forums instead."""
    return bool(member.is_active and not (member.is_superuser or member.is_staff
                                          or permissions.moderates_any(member)))


def can_warn(moderator, member, post=None):
    """May ``moderator`` warn ``member`` (over ``post``, for forum moderators)?"""
    if moderator is None or not moderator.is_authenticated or member is None or member.pk == moderator.pk:
        return False
    if not can_be_warned(member):
        return False
    if moderator.is_forum_moderator:
        return True
    if post is None:
        return False
    return post.topic.forum_id in permissions.moderated_forum_ids(moderator, warn=True)


def may_warn_anyone(user):
    return bool(user is not None and user.is_authenticated
                and (user.is_forum_moderator or permissions.moderated_forum_ids(user, warn=True)))


def points(member, now=None):
    """The member's warning points that haven't expired or been lifted."""
    return Warning.objects.with_points(now).filter(member=member).aggregate(n=Sum("points"))["n"] or 0


def suspended_until(member, now=None):
    """When the member's suspension ends, or None if they aren't suspended."""
    if member is None or not getattr(member, "is_authenticated", False):
        return None
    cached = getattr(member, "_suspended_until", False)
    if cached is not False:
        return cached
    until = Warning.objects.suspending(now).filter(member=member).aggregate(until=Max("suspended_until"))["until"]
    member._suspended_until = until
    return until


def is_indefinite(until, now=None):
    return bool(until and until - (now or timezone.now()) > INDEFINITE / 2)


@transaction.atomic
def warn(member, moderator, *, reason_text, points=0, expire_days=None, suspend_days=0, moderate_days=0,
         note_member="", note_mods="", reason=None, post=None, indefinite=False):
    """Give ``member`` a warning and tell them about it. Returns the Warning."""
    if not can_warn(moderator, member, post):
        raise PermissionError("You can't warn this member.")
    now = timezone.now()
    warning = Warning.objects.create(
        member=member, moderator=moderator, reason=reason, reason_text=reason_text.strip()[:255],
        points=points or 0, note_member=note_member.strip(), note_mods=note_mods.strip(), post=post,
        created_at=now,
        expires_at=now + timedelta(days=expire_days) if expire_days else None,
        suspended_until=(now + INDEFINITE if indefinite
                         else now + timedelta(days=suspend_days) if suspend_days else None),
        moderate_until=now + timedelta(days=moderate_days) if moderate_days else None,
    )
    transaction.on_commit(lambda: tell_member(warning))
    return warning


@transaction.atomic
def lift(warning, moderator):
    """Take a warning back: its points, suspension and post checks stop at once."""
    if warning.revoked_at:
        return warning
    warning.revoked_at, warning.revoked_by = timezone.now(), moderator
    warning.save(update_fields=["revoked_at", "revoked_by"])
    transaction.on_commit(lambda: bell.notify(
        warning.member_id, "warning", "lifted a warning you were given", reverse("moderation:my_warnings"),
        actor=moderator,
    ))
    return warning


def acknowledge(member, warning_ids=None):
    """The member has read their warnings ("I understand")."""
    found = Warning.objects.filter(member=member, acknowledged_at__isnull=True)
    if warning_ids is not None:
        found = found.filter(pk__in=warning_ids)
    return found.update(acknowledged_at=timezone.now())


def unread_warnings(member):
    """Warnings the member hasn't acknowledged yet, shown at the top of every page."""
    return Warning.objects.in_force().filter(member=member, acknowledged_at__isnull=True)


def tell_member(warning):
    """A line in their bell and, if they get member emails, an email. Best effort."""
    url = reverse("moderation:my_warnings")
    try:
        bell.notify(warning.member_id, "warning", "gave you a warning", url,
                    where=warning.reason_text, actor=warning.moderator)
    except Exception:  # noqa: BLE001
        log.warning("Could not add a warning to the member's bell", exc_info=True)
    from apps.forums import subscriptions

    member = warning.member
    if not subscriptions.may_email(member):
        return
    site = site_settings.get()
    context = {"warning": warning, "member": member, "SITE_NAME": site.SITE_NAME,
               "link": subscriptions.absolute(url),
               "indefinite": is_indefinite(warning.suspended_until, warning.created_at)}
    from django.core.mail import EmailMessage

    message = EmailMessage(
        subject=f"{site.SITE_NAME}: you've been given a warning",
        body=render_to_string("moderation/warning_email.txt", context),
        from_email=site.DEFAULT_FROM_EMAIL, to=[member.email],
        headers={"Auto-Submitted": "auto-generated"},
    )
    subscriptions.send_emails([message])
