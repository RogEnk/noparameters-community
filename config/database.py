"""Database URL parsing shared by Django settings and the setup connection check."""

import re
import warnings

import environ


def database_config(url, *, debug):
    """Return a Django database configuration for supported DATABASE_URLs."""
    # django-environ understands mysql:// but not mariadb://; both use Django's
    # MySQL backend and the same client driver.
    url = re.sub(r"^mariadb://", "mysql://", url, count=1, flags=re.IGNORECASE)
    config = environ.Env.db_url_config(url)
    engine = config.get("ENGINE", "")
    if engine == "django.db.backends.mysql":
        options = config.setdefault("OPTIONS", {})
        options["charset"] = "utf8mb4"
        options.setdefault("connect_timeout", 5)
    elif engine == "django.db.backends.sqlite3" and not debug:
        warnings.warn(
            "SQLite is intended for development only; configure PostgreSQL or MySQL/MariaDB for production.",
            RuntimeWarning,
            stacklevel=2,
        )
    return config
