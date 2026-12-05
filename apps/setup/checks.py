"""Try each connection the wizard is about to save, so mistakes show up before the restart.

Each check returns (ok, message).
"""

import os
import smtplib
import socket
import ssl

import environ
from config.database import database_config


def _short(exc):
    text = str(exc).strip().splitlines()
    return text[0] if text else exc.__class__.__name__


def database(url):
    from django.db.utils import ConnectionHandler

    try:
        config = database_config(url, debug=True)
    except Exception as exc:  # noqa: BLE001 - shown to the person
        return False, f"That database address isn't valid: {_short(exc)}"
    if "postgresql" in config.get("ENGINE", ""):
        config.setdefault("OPTIONS", {})["connect_timeout"] = 5
    handler = ConnectionHandler({"default": config})  # its own handler, not the site's
    conn = handler["default"]
    try:
        conn.ensure_connection()
        tables = conn.introspection.table_names()
    except Exception as exc:  # noqa: BLE001
        return False, f"Couldn't connect to the database: {_short(exc)}"
    finally:
        conn.close()
    if "accounts_user" in tables:
        return True, "Connected. It already holds a forum, which will be kept."
    if tables:
        return True, f"Connected. It already has {len(tables)} other tables; the forum's are added beside them."
    return True, "Connected. The database is empty, so the forum's tables are created on restart."


def redis(url):
    import redis as redis_lib

    try:
        client = redis_lib.Redis.from_url(url, socket_connect_timeout=5, socket_timeout=5)
        client.ping()
        client.close()
    except Exception as exc:  # noqa: BLE001
        return False, f"Couldn't reach Redis: {_short(exc)}"
    return True, "Connected."


def in_container():
    return os.path.exists("/run/.containerenv") or os.path.exists("/.dockerenv")


def email(url):
    try:
        config = environ.Env.email_url_config(url)
    except Exception as exc:  # noqa: BLE001
        return False, f"Those mail settings aren't valid: {_short(exc)}"
    host, port = config.get("EMAIL_HOST"), config.get("EMAIL_PORT")
    context = ssl.create_default_context()
    try:
        if config.get("EMAIL_USE_SSL"):
            server = smtplib.SMTP_SSL(host, port, timeout=10, context=context)
        else:
            server = smtplib.SMTP(host, port, timeout=10)
            if config.get("EMAIL_USE_TLS"):
                server.starttls(context=context)
        try:
            if config.get("EMAIL_HOST_USER"):
                server.login(config["EMAIL_HOST_USER"], config.get("EMAIL_HOST_PASSWORD") or "")
        finally:
            try:
                server.quit()
            except smtplib.SMTPException:
                pass
    except smtplib.SMTPAuthenticationError:
        return False, "The mail server turned down that username and password."
    except ssl.SSLCertVerificationError as exc:
        return False, (f"The mail server's certificate doesn't match {host} ({exc.verify_message}). "
                       "Use the host name on its certificate.")
    except (ConnectionRefusedError, socket.timeout, TimeoutError) as exc:
        hint = ""
        if in_container():
            hint = (" If the mail server runs on this same machine, the forum can't reach it at its public "
                    "address from inside its container: add MAIL_HOST=" + str(host) + " to the server's .env "
                    "(see docs/DEPLOY.md), or skip mail for now.")
        return False, f"Couldn't reach {host} on port {port}: {_short(exc)}.{hint}"
    except (OSError, smtplib.SMTPException) as exc:
        return False, f"Couldn't use the mail server: {_short(exc)}"
    return True, "Signed in to the mail server." if config.get("EMAIL_HOST_USER") else "Connected."
