import os
import stat
import tempfile
from pathlib import Path
from unittest import mock

import environ
from django.conf import settings
from django.core import signing
from django.test import TestCase, override_settings

from apps.accounts.models import User
from apps.pages.models import SiteSettings
from apps.setup import envfile, keyfile, state, views
from apps.setup.forms import SettingsForm
from config.database import database_config

SETUP_MODE = {
    "SETUP_MODE": True,
    "ROOT_URLCONF": "apps.setup.setup_mode_urls",
    "SESSION_ENGINE": "django.contrib.sessions.backends.signed_cookies",
    "ALLOWED_HOSTS": ["*"],
    "SERVER_ENV": frozenset(),
}


class FilesMixin:
    def setUp(self):
        super().setUp()
        self.dir = Path(tempfile.mkdtemp())
        self.env_file = self.dir / "settings.env"
        self.key_file = self.dir / "setup.key"
        files = override_settings(ENV_FILE=self.env_file, SETUP_KEY_FILE=self.key_file,
                                  SETUP_FILES_SHOWN=str(self.dir))
        files.enable()
        self.addCleanup(files.disable)
        state.finished = False
        keyfile._failures.update(count=0, until=0.0)
        self.addCleanup(setattr, state, "finished", False)

    def enter_code(self):
        code = keyfile.ensure_key()
        return self.client.post("/setup/", {"code": code})


class EnvFileTests(TestCase):
    def test_replaces_appends_and_removes_lines(self):
        path = Path(tempfile.mkdtemp()) / ".env"
        path.write_text("# keep me\nPOSTGRES_PASSWORD=abc\nSECRET_KEY=old\nSETUP_STAGE=admin\n")
        envfile.write(path, {"SECRET_KEY": "new", "URL_PREFIX": ""}, remove={"SETUP_STAGE"})
        self.assertEqual(path.read_text(), "# keep me\nPOSTGRES_PASSWORD=abc\nSECRET_KEY=new\n\nURL_PREFIX=\n")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)

    def test_new_file_gets_a_header(self):
        path = Path(tempfile.mkdtemp()) / "sub" / "settings.env"
        envfile.write(path, {"SECRET_KEY": "x"})
        self.assertTrue(path.read_text().startswith("# Written by the setup wizard"))

    def test_line_breaks_refused(self):
        with self.assertRaises(ValueError):
            envfile.write(Path(tempfile.mkdtemp()) / ".env", {"A": "1\nB=2"})


class KeyFileTests(FilesMixin, TestCase):
    def test_creates_a_private_key_once(self):
        code = keyfile.ensure_key()
        self.assertEqual(len(code), 23)
        self.assertEqual(keyfile.ensure_key(), code)
        self.assertEqual(stat.S_IMODE(os.stat(self.key_file).st_mode), 0o600)

    def test_uploaded_key_is_used_and_short_one_left_alone(self):
        self.key_file.write_text("short\n")
        self.assertIsNone(keyfile.ensure_key())
        self.assertEqual(self.key_file.read_text(), "short\n")
        self.key_file.write_text("  my own long setup code \n")
        self.assertEqual(keyfile.ensure_key(), "my own long setup code")
        self.assertTrue(keyfile.check("my own long setup code"))

    def test_too_many_wrong_codes_lock_it(self):
        code = keyfile.ensure_key()
        for _ in range(keyfile.MAX_FAILURES):
            self.assertFalse(keyfile.check("wrong"))
        self.assertTrue(keyfile.locked_out())
        self.assertFalse(keyfile.check(code))


class SettingsFormTests(TestCase):
    def form(self, **data):
        base = {"site_addresses": "https://Example.com\nhttps://www.example.com/", "url_prefix": "/forums/",
                "db_host": "db", "db_port": 5432, "db_name": "forums", "db_user": "forums",
                "db_password": "p@ss/word:1", "mail_security": "starttls"}
        base.update(data)
        return SettingsForm(base)

    @override_settings(SERVER_ENV=frozenset())
    def test_values_round_trip_through_django_environ(self):
        form = self.form(mail_host="mail.example.com", mail_port=587, mail_user="noreply@example.com",
                         mail_password="a b@c")
        self.assertTrue(form.is_valid(), form.errors)
        values = form.values()
        self.assertEqual(values["ALLOWED_HOSTS"], "example.com,www.example.com")
        self.assertEqual(values["CSRF_TRUSTED_ORIGINS"], "https://example.com,https://www.example.com")
        self.assertEqual(values["URL_PREFIX"], "forums")
        db = environ.Env.db_url_config(values["DATABASE_URL"])
        self.assertEqual((db["HOST"], db["NAME"], db["USER"], db["PASSWORD"]), ("db", "forums", "forums", "p@ss/word:1"))
        mail = environ.Env.email_url_config(values["EMAIL_URL"])
        self.assertEqual((mail["EMAIL_HOST_USER"], mail["EMAIL_HOST_PASSWORD"]), ("noreply@example.com", "a b@c"))
        self.assertTrue(mail["EMAIL_USE_TLS"])
        self.assertEqual(form.new_prefix(), "/forums/")

    @override_settings(SERVER_ENV=frozenset())
    def test_addresses_with_paths_are_refused(self):
        form = self.form(site_addresses="https://example.com/forums/")
        self.assertFalse(form.is_valid())
        self.assertIn("without a path", str(form.errors["site_addresses"]))

    @override_settings(SERVER_ENV=frozenset({"DATABASE_URL", "REDIS_URL", "URL_PREFIX"}), URL_PREFIX="forums/")
    def test_values_set_by_the_server_are_left_alone(self):
        form = SettingsForm({"site_addresses": "https://example.com", "mail_security": "starttls"})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(set(form.values()), {"ALLOWED_HOSTS", "CSRF_TRUSTED_ORIGINS"})
        self.assertEqual(form.new_prefix(), "/forums/")


class ChecksTests(TestCase):
    def test_database_check(self):
        from apps.setup import checks

        ok, message = checks.database(f"sqlite:///{tempfile.mkdtemp()}/x.sqlite3")
        self.assertTrue(ok, message)
        ok, message = checks.database("postgres://u:p@127.0.0.1:1/none")
        self.assertFalse(ok)
        self.assertIn("Couldn't connect", message)

    def test_database_url_configurations(self):
        postgres = database_config("postgres://u:p@db/forum", debug=True)
        self.assertEqual(postgres["ENGINE"], "django.db.backends.postgresql")

        mysql = database_config("mysql://u:p@db:3306/forum", debug=True)
        self.assertEqual(mysql["ENGINE"], "django.db.backends.mysql")
        self.assertEqual(mysql["OPTIONS"]["charset"], "utf8mb4")
        self.assertEqual(mysql["OPTIONS"]["connect_timeout"], 5)

        mariadb = database_config("mariadb://u:p@db/forum", debug=True)
        self.assertEqual(mariadb["ENGINE"], "django.db.backends.mysql")
        self.assertEqual(mariadb["OPTIONS"]["charset"], "utf8mb4")

        sqlite = database_config("sqlite:///:memory:", debug=True)
        self.assertEqual(sqlite["ENGINE"], "django.db.backends.sqlite3")

    def test_production_sqlite_warns_without_raising(self):
        with self.assertWarnsRegex(RuntimeWarning, "SQLite is intended for development only"):
            config = database_config("sqlite:///:memory:", debug=False)
        self.assertEqual(config["ENGINE"], "django.db.backends.sqlite3")

    def test_mail_check_reports_refused_connection(self):
        from apps.setup import checks

        ok, message = checks.email("smtp://127.0.0.1:1")
        self.assertFalse(ok)
        self.assertIn("Couldn't reach 127.0.0.1", message)


@override_settings(**SETUP_MODE)
class SetupModeTests(FilesMixin, TestCase):
    def post_settings(self, **data):
        base = {"site_addresses": "https://example.com", "url_prefix": "forums", "db_host": "db",
                "db_port": 5432, "db_name": "forums", "db_user": "forums", "db_password": "secret",
                "mail_security": "starttls"}
        base.update(data)
        return self.client.post("/setup/settings/", base)

    def test_every_page_leads_to_the_wizard(self):
        response = self.client.get("/some/forum/page/")
        self.assertRedirects(response, "/setup/", fetch_redirect_response=False)
        self.assertEqual(self.client.get("/healthz").content, b"setup")

    def test_code_is_required(self):
        self.assertRedirects(self.client.get("/setup/settings/"), "/setup/", fetch_redirect_response=False)
        response = self.client.get("/setup/")
        self.assertContains(response, "setup.key")
        self.assertTrue(self.key_file.exists())
        response = self.client.post("/setup/", {"code": "nope"})
        self.assertContains(response, "the code in setup.key")
        self.assertRedirects(self.enter_code(), "/setup/settings/", fetch_redirect_response=False)
        self.assertContains(self.client.get("/setup/settings/"), "Test and save")

    @mock.patch("apps.setup.views.restart_soon")
    @mock.patch("apps.setup.checks.database", return_value=(True, "Connected."))
    def test_saves_settings_and_restarts(self, database, restart):
        self.env_file.write_text("POSTGRES_PASSWORD=keep\n")
        self.enter_code()
        response = self.post_settings()
        self.assertContains(response, "Restarting")
        self.assertContains(response, "/forums/setup/status/")
        restart.assert_called_once()
        database.assert_called_once_with("postgres://forums:secret@db:5432/forums")
        saved = {}
        for line in self.env_file.read_text().splitlines():
            if "=" in line and not line.startswith("#"):
                name, value = line.split("=", 1)
                saved[name] = value
        self.assertEqual(saved["POSTGRES_PASSWORD"], "keep")
        self.assertEqual(saved["SETUP_STAGE"], "admin")
        self.assertEqual(saved["ALLOWED_HOSTS"], "example.com")
        self.assertGreater(len(saved["SECRET_KEY"]), 40)
        self.assertNotIn("EMAIL_URL", saved)
        # Step 2 can trust the browser that finished step 1.
        token = response.cookies[views.HANDOFF_COOKIE].value
        self.assertTrue(signing.loads(token, key=saved["SECRET_KEY"], salt=views.HANDOFF_SALT))

    @mock.patch("apps.setup.views.restart_soon")
    @mock.patch("apps.setup.checks.email", return_value=(False, "The mail server turned down that username and password."))
    @mock.patch("apps.setup.checks.database", return_value=(True, "Connected."))
    def test_failed_check_saves_nothing(self, database, email, restart):
        self.enter_code()
        response = self.post_settings(mail_host="mail.example.com", mail_port=587, mail_user="a", mail_password="b")
        self.assertContains(response, "turned down")
        self.assertFalse(self.env_file.exists())
        restart.assert_not_called()

    @mock.patch("apps.setup.views.restart_soon")
    @mock.patch("apps.setup.envfile.write", side_effect=PermissionError("Permission denied"))
    @mock.patch("apps.setup.checks.database", return_value=(True, "Connected."))
    def test_unwritable_file_shows_its_text(self, database, write, restart):
        self.enter_code()
        response = self.post_settings()
        self.assertContains(response, "couldn't be saved")
        self.assertContains(response, "DATABASE_URL=postgres://forums:secret@db:5432/forums")
        restart.assert_not_called()

    def test_status(self):
        self.assertEqual(self.client.get("/setup/status/").json(), {"stage": "settings"})

    @override_settings(SETUP_COMPLETE=True)
    def test_off_once_complete(self):
        self.assertEqual(self.client.get("/setup/").status_code, 404)


@override_settings(SETUP_STAGE="admin", ROOT_URLCONF="apps.setup.tests.urls")
class AdminStepTests(FilesMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.env_file.write_text("SECRET_KEY=x\nSETUP_STAGE=admin\n")

    def handoff(self):
        token = signing.dumps(True, salt=views.HANDOFF_SALT)
        self.client.cookies[views.HANDOFF_COOKIE] = token

    def post_admin(self, **data):
        base = {"site_name": "Test Club", "time_zone": "Europe/London", "from_email": "Club <noreply@example.com>",
                "username": "Founder", "email": "founder@example.com",
                "password1": "a long Passphrase 42", "password2": "a long Passphrase 42"}
        base.update(data)
        return self.client.post("/setup/admin/", base)

    def test_handoff_cookie_skips_the_code(self):
        self.handoff()
        self.assertRedirects(self.client.get("/setup/"), "/setup/admin/", fetch_redirect_response=False)

    def test_bad_handoff_cookie_asks_for_the_code(self):
        self.client.cookies[views.HANDOFF_COOKIE] = signing.dumps(True, key="other", salt=views.HANDOFF_SALT)
        self.assertContains(self.client.get("/setup/"), "Setup code")

    def test_creates_admin_and_switches_itself_off(self):
        keyfile.ensure_key()
        self.handoff()
        response = self.post_admin()
        self.assertRedirects(response, "/setup/done/", fetch_redirect_response=False)
        user = User.objects.get(username="Founder")
        self.assertTrue(user.is_superuser and user.is_staff and user.check_password("a long Passphrase 42"))
        row = SiteSettings.objects.get(pk=1)
        self.assertEqual((row.site_name, row.time_zone, row.default_from_email),
                         ("Test Club", "Europe/London", "Club <noreply@example.com>"))
        self.assertEqual(self.env_file.read_text(), "SECRET_KEY=x\n\nSETUP_COMPLETE=True\n")
        self.assertFalse(self.key_file.exists())
        done = self.client.get("/setup/done/")
        self.assertContains(done, "Add a passkey")
        self.assertEqual(self.client.get("/setup/").status_code, 404)
        self.assertEqual(self.client.get("/setup/admin/").status_code, 404)

    def test_password_rules_apply(self):
        self.handoff()
        response = self.post_admin(password1="founder", password2="founder")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.exists())
        self.assertIn("SETUP_STAGE=admin", self.env_file.read_text())

    @override_settings(MIDDLEWARE=["apps.setup.middleware.SetupPendingMiddleware", *settings.MIDDLEWARE])
    def test_site_pages_lead_to_the_wizard_until_done(self):
        self.assertRedirects(self.client.get("/"), "/setup/", fetch_redirect_response=False)
        self.assertEqual(self.client.get("/setup/status/").json(), {"stage": "admin"})
        state.finished = True
        self.assertEqual(self.client.get("/").status_code, 200)


class NormalSiteTests(TestCase):
    def test_wizard_is_not_there(self):
        self.assertEqual(self.client.get("/setup/").status_code, 404)
