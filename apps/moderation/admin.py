from django.contrib import admin

from .models import ForumModerator, Warning, WarningReason


@admin.register(ForumModerator)
class ForumModeratorAdmin(admin.ModelAdmin):
    """Members or groups who moderate only some forums. Moderator groups moderate them all."""

    list_display = ("forum", "user", "group", "include_subforums", "can_warn")
    list_filter = ("forum", "group", "include_subforums", "can_warn")
    list_editable = ("include_subforums", "can_warn")
    raw_id_fields = ("user",)
    search_fields = ("forum__name", "user__username", "group__name")
    fields = ("forum", "user", "group", "include_subforums", "can_warn")


@admin.register(WarningReason)
class WarningReasonAdmin(admin.ModelAdmin):
    list_display = ("name", "points", "points_expire_days", "suspend_days", "moderate_days", "position")
    list_editable = ("points", "points_expire_days", "suspend_days", "moderate_days", "position")


@admin.register(Warning)
class WarningAdmin(admin.ModelAdmin):
    list_display = ("member", "reason_text", "points", "moderator_name", "created_at", "expires_at",
                    "suspended_until", "revoked_at")
    list_filter = ("created_at", "revoked_at")
    search_fields = ("member__username", "moderator_name", "reason_text")
    raw_id_fields = ("member", "moderator", "post", "revoked_by")
    readonly_fields = ("created_at", "acknowledged_at", "ipb_id")
