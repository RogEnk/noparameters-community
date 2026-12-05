import zoneinfo

from django import forms
from django.contrib import admin
from django.db import models
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from apps.forums.templatetags.forum_tags import sanitize

from . import site_settings
from .models import Banner, Favicon, MotdQuote, Page, SidebarBlock, SiteSettings


class PageForm(forms.ModelForm):
    class Meta:
        model = Page
        fields = "__all__"
        widgets = {"content": forms.Textarea(attrs={"class": "rich-text", "rows": 20})}

    def clean_content(self):
        return sanitize(self.cleaned_data["content"])


@admin.register(Page)
class PageAdmin(admin.ModelAdmin):
    form = PageForm
    list_display = ("title", "slug", "is_home", "show_in_nav", "sort_order", "updated_at")
    list_editable = ("show_in_nav", "sort_order")
    prepopulated_fields = {"slug": ("title",)}
    readonly_fields = ("ipb_id",)

    class Media:
        css = {"all": ["vendor/quill-2.0.3/quill.snow.css", "css/admin-editor.css"]}
        js = ["vendor/quill-2.0.3/quill.js", "js/editor.js"]


@admin.register(Banner)
class BannerAdmin(admin.ModelAdmin):
    list_display = ("__str__", "is_active", "updated_at")
    list_editable = ("is_active",)


@admin.register(Favicon)
class FaviconAdmin(admin.ModelAdmin):
    list_display = ("__str__", "preview", "is_active", "updated_at")
    list_editable = ("is_active",)
    readonly_fields = ("preview",)

    @admin.display(description="Icon")
    def preview(self, obj):
        if not obj.pk or not obj.icon:
            return "-"
        return format_html('<img src="{}" alt="" width="32" height="32">', obj.url)


@admin.register(MotdQuote)
class MotdQuoteAdmin(admin.ModelAdmin):
    list_display = ("__str__", "author_name", "laughs", "is_active", "created_at")
    list_editable = ("is_active",)
    list_filter = ("is_active",)
    search_fields = ("text", "author_name")
    raw_id_fields = ("post",)
    readonly_fields = ("laughs", "created_at")


@admin.register(SidebarBlock)
class SidebarBlockAdmin(admin.ModelAdmin):
    list_display = ("title", "kind", "position", "is_active", "height", "shown_to")
    list_editable = ("position", "is_active")
    filter_horizontal = ("groups",)

    @admin.display(description="Shown to")
    def shown_to(self, obj):
        return ", ".join(g.name for g in obj.groups.all()) or "Everyone"
    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        form.base_fields["html"].widget.attrs.update({"rows": 8, "style": "font-family: monospace; width: 90%"})
        return form

    # The HTML is not sanitised, so only superusers may change it.
    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


def _stored(value):
    """A value in effect, as the Site settings form shows it."""
    if isinstance(value, (list, tuple)):
        return "\n".join(value)
    return value


class SiteSettingsForm(forms.ModelForm):
    class Meta:
        model = SiteSettings
        exclude = ["updated_at"]
        widgets = {
            "blocked_email_domains": forms.Textarea(attrs={"rows": 4}),
            "old_urls": forms.Textarea(attrs={"rows": 3}),
            "attachment_file_types": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        zones = sorted(zoneinfo.available_timezones())
        self.fields["time_zone"] = forms.ChoiceField(
            choices=[("", "---------")] + [(z, z) for z in zones], required=False,
            help_text=self.fields["time_zone"].help_text,
        )
        current = site_settings.get()
        for field, (name, _read) in site_settings.FIELDS.items():
            form_field = self.fields[field]
            if isinstance(SiteSettings._meta.get_field(field), models.BooleanField):
                form_field = self.fields[field] = forms.BooleanField(
                    required=False, label=form_field.label, help_text=form_field.help_text,
                )
            # An empty or locked field shows the value in effect, so it's clear what it is.
            if getattr(self.instance, field) in (None, "") or site_settings.in_env(name):
                self.initial[field] = _stored(getattr(current, name))
            if site_settings.in_env(name):
                form_field.disabled = True
                form_field.help_text = format_html(
                    "<strong>Locked: {} is set in .env, which wins.</strong> Remove it there "
                    "(and restart) to change it here. {}", name, mark_safe(form_field.help_text),
                )

    def clean_time_zone(self):
        return self.cleaned_data["time_zone"] or None

    def clean(self):
        cleaned = super().clean()
        # Locked fields only show the .env value; keep whatever was saved here before.
        for field, (name, _read) in site_settings.FIELDS.items():
            if site_settings.in_env(name):
                cleaned[field] = getattr(self.instance, field)
        return cleaned


@admin.register(SiteSettings)
class SiteSettingsAdmin(admin.ModelAdmin):
    """One page of settings that would otherwise need shell access to .env."""

    form = SiteSettingsForm
    fieldsets = [
        ("Site", {"fields": ["site_name", "site_logo", "show_powered_by", "time_zone", "site_url", "unread_days"]}),
        ("Emails", {"fields": ["default_from_email", "topic_emails", "digest_hour", "digest_weekday"]}),
        ("Moderation", {"fields": ["new_member_approval_posts"]}),
        ("Sign-up spam checks", {"fields": [
            "registration_email_confirm", "stopforumspam", "stopforumspam_min_confidence",
            "stopforumspam_timeout", "block_disposable_email", "blocked_email_domains",
            "registration_min_seconds",
        ]}),
        ("Post attachments", {"fields": [
            "attachment_max_mb", "attachment_file_types", "attachment_image_max_px",
        ]}),
        ("Importing from IPB", {"fields": ["ipb_prefix", "old_urls"]}),
    ]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_object(self, request, object_id, from_field=None):
        return SiteSettings.objects.filter(pk=1).first() or SiteSettings(pk=1)

    def changelist_view(self, request, extra_context=None):
        return redirect(reverse("admin:pages_sitesettings_change", args=[1]))
