from django.apps import AppConfig


class IgnoringConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.ignoring"
    verbose_name = "Ignored members"
