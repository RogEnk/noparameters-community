from django.contrib import admin

from .models import IgnoredMember


@admin.register(IgnoredMember)
class IgnoredMemberAdmin(admin.ModelAdmin):
    list_display = ("owner", "ignored", "posts", "signatures", "messages", "chat", "mentions", "created_at")
    search_fields = ("owner__username", "ignored__username")
    raw_id_fields = ("owner", "ignored")
