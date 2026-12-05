from django import forms

from .models import WarningReason

SUSPEND_CHOICES = [
    ("0", "Don't suspend"),
    ("1", "1 day"),
    ("3", "3 days"),
    ("7", "1 week"),
    ("14", "2 weeks"),
    ("30", "30 days"),
    ("90", "90 days"),
    ("indefinite", "Until a moderator lifts it"),
]


class WarnForm(forms.Form):
    reason = forms.ModelChoiceField(
        WarningReason.objects.all(), required=False, label="Ready-made reason", empty_label="Something else (write it below)",
        help_text="A ready-made reason fills in the points and penalties for you.",
    )
    reason_text = forms.CharField(label="Reason", max_length=255, required=False)
    points = forms.IntegerField(min_value=0, max_value=100, initial=1)
    expire_days = forms.IntegerField(
        label="Points expire after (days)", min_value=1, max_value=3650, required=False, initial=90,
        help_text="Leave empty and the points never expire.",
    )
    suspend = forms.ChoiceField(
        label="Suspend", choices=SUSPEND_CHOICES, initial="0",
        help_text="A suspended member can still read, but can't post, chat, message or react.",
    )
    suspend_days = forms.IntegerField(
        label="Or suspend for (days)", min_value=1, max_value=3650, required=False,
        help_text="Any other length, instead of the choice above.",
    )
    moderate_days = forms.IntegerField(
        label="Approve their posts for (days)", min_value=0, max_value=3650, required=False, initial=0,
        help_text="Their posts wait in the approval queue for this long. 0 or empty: not needed.",
    )
    note_member = forms.CharField(
        label="Message to the member", required=False, widget=forms.Textarea(attrs={"rows": 4}),
        help_text="They see this with the warning.",
    )
    note_mods = forms.CharField(
        label="Note for moderators", required=False, widget=forms.Textarea(attrs={"rows": 2}),
        help_text="Only moderators see this.",
    )

    def clean(self):
        cleaned = super().clean()
        reason = cleaned.get("reason")
        if not (cleaned.get("reason_text") or "").strip():
            if reason is None:
                self.add_error("reason_text", "Pick a reason or write one.")
            else:
                cleaned["reason_text"] = reason.name
        suspend = cleaned.get("suspend") or "0"
        cleaned["indefinite"] = suspend == "indefinite" and not cleaned.get("suspend_days")
        if not cleaned.get("suspend_days"):
            cleaned["suspend_days"] = 0 if suspend in ("0", "indefinite") else int(suspend)
        cleaned["moderate_days"] = cleaned.get("moderate_days") or 0
        return cleaned
