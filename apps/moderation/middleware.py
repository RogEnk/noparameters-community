from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect
from django.utils import formats
from django.utils.http import url_has_allowed_host_and_scheme

from . import penalties

# What a suspended member may still send (POST): signing in and out, their
# settings, passkeys, notifications, read markers, follows and their warnings.
ALLOWED_NAMESPACES = {"admin", "notifications", "moderation", "setup"}
ALLOWED_VIEWS = {
    "accounts:login", "accounts:logout", "accounts:delete_account", "accounts:set_theme",
    "accounts:passkeys", "accounts:passkey_delete", "accounts:passkey_register_options",
    "accounts:passkey_register_verify", "accounts:passkey_login_options", "accounts:passkey_login_verify",
    "accounts:password_change", "accounts:password_reset", "accounts:password_reset_confirm",
    "forums:collapse", "forums:mark_read", "forums:follow_topic", "forums:followed", "forums:unsubscribe",
    "messaging:inbox", "messaging:leave", "messaging:email_settings", "messaging:unsubscribe",
}


class SuspensionMiddleware:
    """Suspended members can read, but anything they post is turned away."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return None
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated or user.is_staff:
            return None
        match = request.resolver_match
        if match is None or match.namespace in ALLOWED_NAMESPACES or match.view_name in ALLOWED_VIEWS:
            return None
        until = penalties.suspended_until(user)
        if until is None:
            return None
        text = ("You're suspended, so you can't post until a moderator lifts it."
                if penalties.is_indefinite(until)
                else "You're suspended, so you can't post until "
                     f"{formats.date_format(until, 'DATETIME_FORMAT', use_l10n=True)}.")
        if request.headers.get("X-Requested-With") == "fetch" or "application/json" in request.headers.get("Accept", ""):
            return JsonResponse({"ok": False, "error": text}, status=403)
        messages.error(request, text)
        back = request.META.get("HTTP_REFERER", "")
        if not url_has_allowed_host_and_scheme(back, {request.get_host()}, request.is_secure()):
            back = "moderation:my_warnings"
        return redirect(back)
