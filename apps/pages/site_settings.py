"""Settings an admin can change on the Site settings page.

Each value comes from, in order:

1. The server's environment (.env), when the variable is set there and isn't
   empty. The admin page shows those fields as locked.
2. The Site settings page in the admin, when the field isn't empty.
3. The default in config/settings.py.

Read them with ``site_settings.get().TOPIC_EMAILS`` and so on, not from
``django.conf.settings``.
"""

import os
import re
import time
import zoneinfo

from django.conf import settings
from django.utils import timezone


def _text(value):
    return value.strip()


def _lines(value):
    return [part for part in re.split(r"[\s,]+", value) if part]


def _extensions(value):
    return [part.lower().lstrip(".") for part in _lines(value) if part.lstrip(".")]


# Model field -> (setting / .env name, how to read the stored value)
FIELDS = {
    "site_name": ("SITE_NAME", _text),
    "site_logo": ("SITE_LOGO", _text),
    "show_powered_by": ("SHOW_POWERED_BY", bool),
    "time_zone": ("TIME_ZONE", _text),
    "site_url": ("SITE_URL", lambda v: v.strip().rstrip("/")),
    "default_from_email": ("DEFAULT_FROM_EMAIL", _text),
    "topic_emails": ("TOPIC_EMAILS", lambda v: v.strip().lower()),
    "digest_hour": ("DIGEST_HOUR", int),
    "digest_weekday": ("DIGEST_WEEKDAY", int),
    "unread_days": ("UNREAD_DAYS", int),
    "new_member_approval_posts": ("NEW_MEMBER_APPROVAL_POSTS", int),
    "registration_email_confirm": ("REGISTRATION_EMAIL_CONFIRM", bool),
    "stopforumspam": ("STOPFORUMSPAM", bool),
    "stopforumspam_min_confidence": ("STOPFORUMSPAM_MIN_CONFIDENCE", float),
    "stopforumspam_timeout": ("STOPFORUMSPAM_TIMEOUT", float),
    "block_disposable_email": ("BLOCK_DISPOSABLE_EMAIL", bool),
    "blocked_email_domains": ("BLOCKED_EMAIL_DOMAINS", _lines),
    "registration_min_seconds": ("REGISTRATION_MIN_SECONDS", int),
    "attachment_max_mb": ("ATTACHMENT_MAX_MB", int),
    "attachment_file_types": ("ATTACHMENT_FILE_TYPES", _extensions),
    "attachment_image_max_px": ("ATTACHMENT_IMAGE_MAX_PX", int),
    "ipb_prefix": ("IPB_PREFIX", _text),
    "old_urls": ("OLD_URLS", _lines),
}

# The row is read at most every few seconds per process; saving it clears this.
_CACHE_SECONDS = 5
_cache = {"row": None, "at": 0.0}


def in_env(name):
    """True when .env (or the environment) sets ``name``, so it wins over the admin."""
    return bool(os.environ.get(name, "").strip())


def clear_cache(**kwargs):
    _cache["at"] = 0.0


def _row():
    from .models import SiteSettings

    if time.monotonic() - _cache["at"] > _CACHE_SECONDS:
        _cache["row"] = SiteSettings.objects.filter(pk=1).first()
        _cache["at"] = time.monotonic()
    return _cache["row"]


class Values:
    """The settings in effect, as attributes named like the .env variables."""

    def __init__(self, row):
        for field, (name, read) in FIELDS.items():
            stored = getattr(row, field, None) if row else None
            if in_env(name) or stored is None or stored == "":
                value = getattr(settings, name)
            else:
                value = read(stored)
            setattr(self, name, value)


def get():
    return Values(_row())


def activate_time_zone():
    """Use the admin's time zone, unless .env sets TIME_ZONE (Django already uses that)."""
    name = get().TIME_ZONE
    if name and name != settings.TIME_ZONE:
        try:
            timezone.activate(zoneinfo.ZoneInfo(name))
            return
        except (zoneinfo.ZoneInfoNotFoundError, ValueError):
            pass
    timezone.deactivate()


class TimeZoneMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        activate_time_zone()
        try:
            return self.get_response(request)
        finally:
            timezone.deactivate()
