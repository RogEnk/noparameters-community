"""Per-forum moderators, warnings with suspensions, and posts waiting for approval.

- ``ForumModerator``: a member or group who moderates some forums only. Groups
  marked "moderator" (``MemberGroup.is_moderator``) still moderate everything.
- ``Warning``: a moderator's warning to a member. It can carry points (which
  expire), a suspension (no posting anywhere until a date) and a spell of
  having every post approved first.
- ``PendingPost``: a post held for a moderator to approve, because its author
  is a new member (see the Site settings) or was warned to have posts checked.
"""

from datetime import timedelta

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

# A suspension this long counts as "until a moderator lifts it".
INDEFINITE = timedelta(days=365 * 50)


class ForumModerator(models.Model):
    """Lets a member, or everyone in a group, moderate one forum (and the forums inside it)."""

    forum = models.ForeignKey("forums.Forum", on_delete=models.CASCADE, related_name="moderators")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE,
        related_name="moderated_forums", verbose_name="member",
    )
    group = models.ForeignKey(
        "accounts.MemberGroup", null=True, blank=True, on_delete=models.CASCADE,
        related_name="moderated_forums",
    )
    include_subforums = models.BooleanField(
        default=True, help_text="Also moderate every forum inside this one.",
    )
    can_warn = models.BooleanField(
        default=True, help_text="May warn and suspend members over their posts in these forums.",
    )
    # IPB moderator row this came from (one IPB row can cover many forums).
    ipb_id = models.PositiveIntegerField(null=True, blank=True, db_index=True, editable=False)

    class Meta:
        ordering = ["forum__sort_order", "forum__name", "pk"]
        verbose_name = "forum moderator"
        constraints = [
            models.CheckConstraint(
                condition=(Q(user__isnull=False, group__isnull=True) | Q(user__isnull=True, group__isnull=False)),
                name="forum_moderator_member_or_group",
            ),
            models.UniqueConstraint(
                fields=["forum", "user"], condition=Q(user__isnull=False), name="one_forum_moderator_member",
            ),
            models.UniqueConstraint(
                fields=["forum", "group"], condition=Q(group__isnull=False), name="one_forum_moderator_group",
            ),
        ]

    def __str__(self):
        return f"{self.user or self.group} moderates {self.forum}"


class WarningReason(models.Model):
    """A ready-made warning, such as "Spam" for 3 points, that fills in the warning form."""

    name = models.CharField(max_length=100)
    points = models.PositiveSmallIntegerField(default=1)
    points_expire_days = models.PositiveIntegerField(
        null=True, blank=True, default=90, verbose_name="points expire after (days)",
        help_text="Empty: the points never expire.",
    )
    suspend_days = models.PositiveIntegerField(
        default=0, verbose_name="suspend for (days)", help_text="0: no suspension.",
    )
    moderate_days = models.PositiveIntegerField(
        default=0, verbose_name="approve posts for (days)",
        help_text="Their posts wait for a moderator's approval for this long. 0: not needed.",
    )
    note_member = models.TextField(
        "message to the member", blank=True, help_text="Starting text for the note the member reads.",
    )
    position = models.PositiveIntegerField(default=0)
    ipb_id = models.PositiveIntegerField(null=True, blank=True, unique=True, editable=False)

    class Meta:
        ordering = ["position", "name"]

    def __str__(self):
        return f"{self.name} ({self.points} point{'s' if self.points != 1 else ''})"


class WarningQuerySet(models.QuerySet):
    def in_force(self, now=None):
        """Not lifted by a moderator."""
        return self.filter(revoked_at__isnull=True)

    def with_points(self, now=None):
        now = now or timezone.now()
        return self.in_force().filter(points__gt=0).filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))

    def suspending(self, now=None):
        return self.in_force().filter(suspended_until__gt=now or timezone.now())

    def moderating(self, now=None):
        return self.in_force().filter(moderate_until__gt=now or timezone.now())


class Warning(models.Model):
    member = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="warnings")
    moderator = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )
    moderator_name = models.CharField(max_length=150, blank=True)
    reason = models.ForeignKey(WarningReason, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    reason_text = models.CharField("reason", max_length=255)
    points = models.PositiveSmallIntegerField(default=0)
    note_member = models.TextField("message to the member", blank=True)
    note_mods = models.TextField("note for moderators", blank=True)
    post = models.ForeignKey(
        "forums.Post", null=True, blank=True, on_delete=models.SET_NULL, related_name="warnings",
    )
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField(
        "points expire", null=True, blank=True, help_text="Empty: the points never expire.",
    )
    suspended_until = models.DateTimeField(null=True, blank=True)
    moderate_until = models.DateTimeField("posts approved until", null=True, blank=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField("lifted", null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
        verbose_name="lifted by",
    )
    ipb_id = models.PositiveIntegerField(null=True, blank=True, unique=True, editable=False)

    objects = WarningQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["member", "-created_at"])]

    def __str__(self):
        return f"Warning for {self.member}: {self.reason_text}"

    def save(self, *args, **kwargs):
        if self.moderator and not self.moderator_name:
            self.moderator_name = self.moderator.username
        super().save(*args, **kwargs)

    @property
    def is_revoked(self):
        return self.revoked_at is not None

    @property
    def points_active(self):
        return (not self.is_revoked and self.points > 0
                and (self.expires_at is None or self.expires_at > timezone.now()))

    @property
    def is_suspending(self):
        return not self.is_revoked and bool(self.suspended_until and self.suspended_until > timezone.now())

    @property
    def is_moderating(self):
        return not self.is_revoked and bool(self.moderate_until and self.moderate_until > timezone.now())

    @property
    def suspension_indefinite(self):
        return bool(self.suspended_until and self.suspended_until - self.created_at >= INDEFINITE - timedelta(days=1))


class PendingPost(models.Model):
    """A hidden post waiting for a moderator. Approving shows it; rejecting deletes it."""

    NEW_MEMBER, WARNED = "new_member", "warned"
    WHY = [(NEW_MEMBER, "New member"), (WARNED, "Posts checked after a warning")]

    post = models.OneToOneField("forums.Post", on_delete=models.CASCADE, related_name="pending")
    why = models.CharField(max_length=20, choices=WHY, default=NEW_MEMBER)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["created_at", "pk"]
        verbose_name = "post waiting for approval"
        verbose_name_plural = "posts waiting for approval"

    def __str__(self):
        return f"Post {self.post_id} waiting for approval"
