from django import forms
from django.contrib.auth import get_user_model
from django.urls import reverse_lazy

from . import services
from .models import IgnoredMember


class IgnoreOptionsForm(forms.ModelForm):
    class Meta:
        model = IgnoredMember
        fields = IgnoredMember.KINDS

    def clean(self):
        data = super().clean()
        if not any(data.get(kind) for kind in IgnoredMember.KINDS):
            raise forms.ValidationError("Tick at least one thing to hide, or stop ignoring them.")
        return data


class AddIgnoredForm(IgnoreOptionsForm):
    """Ignore one or more members by name."""

    names = forms.CharField(
        label="Members to ignore", help_text="Member names, separated by commas.",
        widget=forms.TextInput(attrs={
            "data-member-lookup": reverse_lazy("accounts:mention_lookup"),
            "autocomplete": "off", "spellcheck": "false",
        }),
    )

    class Meta(IgnoreOptionsForm.Meta):
        fields = ("names",) + IgnoredMember.KINDS

    def __init__(self, *args, owner=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.owner = owner

    def clean_names(self):
        User = get_user_model()
        names = [n.strip() for n in self.cleaned_data["names"].split(",") if n.strip()]
        members, missing, refused = [], [], []
        for name in dict.fromkeys(names):
            member = User.objects.filter(username__iexact=name, is_active=True).first()
            if member is None:
                missing.append(name)
            elif member.pk == self.owner.pk:
                refused.append(f"{member.username} (that's you)")
            elif not services.can_ignore(self.owner, member):
                refused.append(f"{member.username} (staff can't be ignored)")
            else:
                members.append(member)
        if missing:
            raise forms.ValidationError(f"No member called: {', '.join(missing)}")
        if refused:
            raise forms.ValidationError(f"Can't ignore: {', '.join(refused)}")
        if not members:
            raise forms.ValidationError("Add at least one member.")
        return members
