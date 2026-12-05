from django.conf import settings
from django.db import models
from django.utils import timezone


class IgnoredMember(models.Model):
    """One member ignoring another, and what of theirs to hide (as in IPB).

    Hidden posts, private messages and chatbox lines are folded away behind a
    "Show anyway" button, not removed. Staff can't be ignored (see services).
    """

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ignoring",
    )
    ignored = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ignored_by",
    )
    posts = models.BooleanField("Hide their posts", default=True)
    signatures = models.BooleanField("Hide their signature", default=True)
    messages = models.BooleanField(
        "Hide their private messages", default=True,
        help_text="They can't start a conversation with you or add you to one, "
                  "and their messages in conversations you share are folded away.",
    )
    chat = models.BooleanField("Hide their chatbox messages", default=True)
    mentions = models.BooleanField(
        "Ignore their @mentions", default=True,
        help_text="No pop-up or notification when they mention you.",
    )
    created_at = models.DateTimeField(default=timezone.now)

    KINDS = ("posts", "signatures", "messages", "chat", "mentions")

    class Meta:
        ordering = ["ignored__username"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "ignored"], name="ignore_once"),
        ]

    def __str__(self):
        return f"{self.owner} ignores {self.ignored}"
