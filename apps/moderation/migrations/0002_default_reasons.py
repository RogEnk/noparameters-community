from django.db import migrations

REASONS = [
    ("Spam or advertising", 5, 180, 0, 30, 10),
    ("Abusive or harassing", 3, 90, 0, 0, 20),
    ("Off topic or in the wrong place", 1, 30, 0, 0, 30),
    ("Inappropriate content", 2, 90, 0, 0, 40),
]


def add(apps, schema_editor):
    WarningReason = apps.get_model("moderation", "WarningReason")
    if WarningReason.objects.exists():
        return
    for name, points, expire, suspend, moderate, position in REASONS:
        WarningReason.objects.create(
            name=name, points=points, points_expire_days=expire, suspend_days=suspend,
            moderate_days=moderate, position=position,
        )


class Migration(migrations.Migration):
    dependencies = [("moderation", "0001_initial")]
    operations = [migrations.RunPython(add, migrations.RunPython.noop)]
