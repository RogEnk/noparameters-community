"""Django settings for the Forums project.

All deployment-specific values come from environment variables (or a .env
file in the project root). See .env.example for the full list.
"""

import os
import sys
import tempfile
from pathlib import Path

import environ
from config.database import database_config

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env(
    DEBUG=(bool, False),
    ALLOWED_HOSTS=(list, ["localhost", "127.0.0.1"]),
    CSRF_TRUSTED_ORIGINS=(list, []),
    REDIS_URL=(str, ""),
    TIME_ZONE=(str, "UTC"),
)
# The settings file: .env next to manage.py, unless ENV_FILE points elsewhere
# (compose.prod.yaml keeps it in data/config/ so the setup wizard can write it).
ENV_FILE = Path(os.environ.get("ENV_FILE") or BASE_DIR / ".env")
# An empty value for these means nothing, so let the settings file fill it in
# (compose passes SECRET_KEY= when the server's .env doesn't set it).
for _name in ("SECRET_KEY", "DATABASE_URL", "REDIS_URL", "EMAIL_URL", "ALLOWED_HOSTS", "CSRF_TRUSTED_ORIGINS"):
    if not os.environ.get(_name, "x").strip():
        del os.environ[_name]
# What the server itself sets (compose, systemd, a hosting panel). These win
# over the settings file, and the setup wizard shows them as fixed.
SERVER_ENV = frozenset(os.environ)
environ.Env.read_env(ENV_FILE, overwrite=False)

DEBUG = env("DEBUG")
INSECURE_KEY = "insecure-dev-key-change-me"
SECRET_KEY = env("SECRET_KEY", default=INSECURE_KEY)

# First-run setup (apps/setup). With no SECRET_KEY on a real server the forum
# starts in setup mode: it only serves the setup wizard at /setup/, which
# writes the settings file. SETUP_STAGE=admin then asks for the first admin
# account, and SETUP_COMPLETE=True switches the wizard off for good.
SETUP_COMPLETE = env.bool("SETUP_COMPLETE", default=False)
SETUP_STAGE = "" if SETUP_COMPLETE else env("SETUP_STAGE", default="")
SETUP_KEY_FILE = Path(env("SETUP_KEY_FILE", default=str(ENV_FILE.parent / "setup.key")))
# Where the wizard tells people to find these files (the server's own path when
# that differs from the container's).
SETUP_FILES_SHOWN = env("SETUP_FILES_SHOWN", default=str(ENV_FILE.parent))
SETUP_MODE = SECRET_KEY == INSECURE_KEY and not DEBUG and not SETUP_COMPLETE and "test" not in sys.argv
if SETUP_MODE:
    import secrets

    # Only for the wizard's own cookies; the wizard writes the real one.
    SECRET_KEY = secrets.token_urlsafe(50)
elif SECRET_KEY == INSECURE_KEY and not DEBUG and "test" not in sys.argv:
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured("Set SECRET_KEY (or DEBUG=True for local development).")
# localhost is always allowed so the container health check can reach Django.
ALLOWED_HOSTS = [*env("ALLOWED_HOSTS"), "localhost", "127.0.0.1"]
CSRF_TRUSTED_ORIGINS = env("CSRF_TRUSTED_ORIGINS")

INSTALLED_APPS = [
    "daphne",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.sitemaps",
    "channels",
    "apps.accounts",
    "apps.forums",
    "apps.polls",
    "apps.messaging",
    "apps.chat",
    "apps.importer",
    "apps.pages",
    "apps.gallery",
    "apps.downloads",
    "apps.events",
    "apps.addons",
    "apps.setup",
    "apps.donations",
    "apps.notifications",
    "apps.reports",
    "apps.ignoring",
    "apps.daily",
    "apps.moderation",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.pages.site_settings.TimeZoneMiddleware",
    "apps.accounts.middleware.LastActivityMiddleware",
    "apps.addons.middleware.AddonMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "apps.moderation.middleware.SuspensionMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.pages.context_processors.nav_pages",
                "apps.messaging.context_processors.unread_messages",
                "apps.forums.context_processors.missed_reactions",
                "apps.notifications.context_processors.notification_bell",
                "apps.donations.context_processors.donations",
                "apps.reports.context_processors.open_reports",
                "apps.moderation.context_processors.moderation",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# Postgres in containers; falls back to SQLite for quick local runs and tests.
DATABASES = {
    "default": database_config(
        env("DATABASE_URL", default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}"), debug=DEBUG,
    ),
}

# The old IPB MySQL database, read by `manage.py import_ipb`. The importer
# connects with PyMySQL directly, so this is not a Django database alias.
IPB_DATABASE_URL = env("IPB_DATABASE_URL", default="")
# IPB's uploads and downloads folders as the forum sees them, for imports
# started from the admin (compose.prod.yaml mounts them here).
IPB_UPLOADS_DIR = env("IPB_UPLOADS_DIR", default="")
IPB_DOWNLOADS_DIR = env("IPB_DOWNLOADS_DIR", default="")
# IPB's table prefix, and the old forum's addresses (space separated) so links
# to it inside posts point at the new forum. Both can be set in the admin too.
IPB_PREFIX = env("IPB_PREFIX", default="")
OLD_URLS = env("OLD_URLS", default="").split()
# Where imports started from the admin write their progress.
IMPORT_LOG_DIR = env("IMPORT_LOG_DIR", default=os.path.join(tempfile.gettempdir(), "forum-imports"))

# Realtime chatbox: Redis channel layer when available, in-memory otherwise.
REDIS_URL = env("REDIS_URL")
if REDIS_URL:
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            # redis-py 8 gives up on a read after 5 seconds by default, but
            # channels_redis waits up to 5 seconds for each new message, so idle
            # WebSockets (chatbox, pop-ups) kept dropping. Allow longer reads.
            "CONFIG": {"hosts": [{"address": REDIS_URL, "socket_timeout": 30}]},
        }
    }
else:
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}

AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = ["apps.accounts.backends.NameOrEmailBackend"]

# IPB 4 stores bcrypt hashes; the IPB hasher lets imported members keep their
# passwords. Django upgrades the hash to PBKDF2 on their first login.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.BCryptSHA256PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
    "apps.accounts.hashers.IPBBcryptPasswordHasher",
    "apps.accounts.hashers.IPBLegacyMD5PasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = env("TIME_ZONE")
USE_I18N = True
USE_TZ = True

# Where the forum lives on the site. "forums/" serves it at
# https://example.com/forums/, matching the old IPB address. Empty = site root.
URL_PREFIX = env("URL_PREFIX", default="").strip("/")
URL_PREFIX = f"{URL_PREFIX}/" if URL_PREFIX else ""

STATIC_URL = f"/{URL_PREFIX}static/"
STATIC_ROOT = env("STATIC_ROOT", default=str(BASE_DIR / "staticfiles"))
# Noto Emoji pictures (emoticons and post reactions) are served as /static/noto/.
STATICFILES_DIRS = [BASE_DIR / "static", ("noto", BASE_DIR / "apps" / "chat" / "emoticons" / "noto")]
# WhiteNoise serves static files from Django itself, so the web server only
# needs to proxy requests.
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}
MEDIA_URL = f"/{URL_PREFIX}media/"
MEDIA_ROOT = env("MEDIA_ROOT", default=str(BASE_DIR / "media"))

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "forums:index"
LOGOUT_REDIRECT_URL = "forums:index"

# From here on, the site name and logo, emails, digests and sign-up spam checks
# (and TIME_ZONE, IPB_PREFIX, OLD_URLS above) can also be changed on the
# admin's Site settings page; see apps/pages/site_settings.py. A value set in
# .env wins over the admin.

# Outgoing mail (password resets). Prints to the console unless EMAIL_URL is
# set, e.g. smtp+tls://user:password@smtp.example.com:587
vars().update(env.email_url("EMAIL_URL", default="consolemail://"))
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="forums@localhost")
SITE_NAME = env("SITE_NAME", default="Forums")
# Don't let a mail server that stops answering hang a page (seconds).
EMAIL_TIMEOUT = env.int("EMAIL_TIMEOUT", default=20)
# The site's address for links in emails sent outside a page request, such as
# digests, e.g. https://example.com. Defaults to the first CSRF_TRUSTED_ORIGINS.
SITE_URL = env("SITE_URL", default=(CSRF_TRUSTED_ORIGINS or ["http://localhost:8000"])[0]).rstrip("/")

# Topic follow emails (apps/forums/subscriptions.py): "all" members, only
# "staff" (for testing on a copy of a live forum), or "off".
TOPIC_EMAILS = env("TOPIC_EMAILS", default="all").strip().lower()
# Daily digests go out at this hour (site TIME_ZONE); weekly ones at the same
# hour on this weekday (0 = Monday ... 6 = Sunday). Needs the hourly digest job
# (scripts/send-digests.sh, see docs/DEPLOY.md).
DIGEST_HOUR = env.int("DIGEST_HOUR", default=7)
DIGEST_WEEKDAY = env.int("DIGEST_WEEKDAY", default=0)

# Unread markers (apps/forums/unread.py): posts older than this many days
# count as read for everyone, which keeps "Unread content" short and fast.
UNREAD_DAYS = env.int("UNREAD_DAYS", default=30)

# New-member post approval (apps/moderation/approval.py): a member's posts wait
# for a moderator until this many have been approved. 0 turns it off.
NEW_MEMBER_APPROVAL_POSTS = env.int("NEW_MEMBER_APPROVAL_POSTS", default=0)

# Sign-up spam checks (apps/accounts/spam.py). Each can be turned off.
# New accounts stay inactive until the emailed confirmation link is clicked.
REGISTRATION_EMAIL_CONFIRM = env.bool("REGISTRATION_EMAIL_CONFIRM", default=True)
# Look up the sign-up's IP and (hashed) email at stopforumspam.com.
STOPFORUMSPAM = env.bool("STOPFORUMSPAM", default=True)
STOPFORUMSPAM_MIN_CONFIDENCE = env.float("STOPFORUMSPAM_MIN_CONFIDENCE", default=25.0)
STOPFORUMSPAM_TIMEOUT = env.float("STOPFORUMSPAM_TIMEOUT", default=4.0)
# Refuse throwaway mail services (apps/accounts/data/disposable_domains.txt),
# plus any domains listed here, e.g. BLOCKED_EMAIL_DOMAINS=spam.example,junk.example
BLOCK_DISPOSABLE_EMAIL = env.bool("BLOCK_DISPOSABLE_EMAIL", default=True)
BLOCKED_EMAIL_DOMAINS = env.list("BLOCKED_EMAIL_DOMAINS", default=[])
# Bots fill in forms instantly; people take longer than this.
REGISTRATION_MIN_SECONDS = env.int("REGISTRATION_MIN_SECONDS", default=4)
# Files members attach to posts (apps/forums/attachments.py): the largest
# file in megabytes, the file types allowed (by extension), and the longest side
# of uploaded photos in pixels (bigger ones are shrunk; 0 keeps them as they are).
ATTACHMENT_MAX_MB = env.int("ATTACHMENT_MAX_MB", default=20)
ATTACHMENT_FILE_TYPES = env.list("ATTACHMENT_FILE_TYPES", default=[
    "jpg", "jpeg", "png", "gif", "webp", "pdf", "txt", "csv", "zip", "7z", "rar",
    "doc", "docx", "xls", "xlsx", "ppt", "pptx", "odt", "ods", "odp", "mp3", "m4a", "wav", "mp4", "mov",
])
ATTACHMENT_IMAGE_MAX_PX = env.int("ATTACHMENT_IMAGE_MAX_PX", default=2000)
# Optional header logo: a full URL, or a path under MEDIA_URL such as "site/logo.png".
SITE_LOGO = env("SITE_LOGO", default="")

# The "Powered by Djangora" credit in the site footer. The version comes from
# APP_VERSION, else from the .version file that scripts/update.sh writes from
# the latest git tag (e.g. v1.5); with neither, no version is shown.
SHOW_POWERED_BY = env.bool("SHOW_POWERED_BY", default=True)
APP_VERSION = env("APP_VERSION", default="")
if not APP_VERSION:
    try:
        APP_VERSION = (BASE_DIR / ".version").read_text().strip()[:40]
    except OSError:
        pass

# Production hardening. The web server terminates HTTPS and forwards X-Forwarded-Proto.
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SECURE_REFERRER_POLICY = "same-origin"
    SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=0)
    SECURE_HSTS_INCLUDE_SUBDOMAINS = False

# Passkeys (apps/accounts/passkeys.py) are tied to the site's domain. Set
# PASSKEY_RP_ID only to share them across subdomains, e.g. example.com.
PASSKEY_RP_ID = env("PASSKEY_RP_ID", default="")

if SETUP_STAGE == "admin":
    # The wizard's second step: every page leads to it until an admin exists.
    MIDDLEWARE.insert(0, "apps.setup.middleware.SetupPendingMiddleware")

if SETUP_MODE:
    # Nothing else is configured yet, maybe not even the database: serve only
    # the wizard, keep its session in a signed cookie, and accept any host
    # name and plain HTTP until the real settings are in place.
    ROOT_URLCONF = "apps.setup.setup_mode_urls"
    ALLOWED_HOSTS = ["*"]
    # (The auth and messages parts stay only so Django's checks pass; the
    # wizard's pages never touch them.)
    MIDDLEWARE = [
        "django.middleware.security.SecurityMiddleware",
        "django.contrib.sessions.middleware.SessionMiddleware",
        "django.middleware.common.CommonMiddleware",
        "django.middleware.csrf.CsrfViewMiddleware",
        "django.contrib.auth.middleware.AuthenticationMiddleware",
        "django.contrib.messages.middleware.MessageMiddleware",
        "django.middleware.clickjacking.XFrameOptionsMiddleware",
    ]
    SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = False
    TEMPLATES[0]["OPTIONS"]["context_processors"] = [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", default="INFO")},
    "loggers": {"django.request": {"level": env("REQUEST_LOG_LEVEL", default="ERROR")}},
}
