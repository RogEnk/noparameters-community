from django.db import models


class SingletonPkConstraint(models.CheckConstraint):
    """CHECK (pk = 1), skipped in the database on MySQL/MariaDB.

    Those engines reject AUTO_INCREMENT columns inside a CHECK clause. The
    constraint is still enforced there by Django's model validation.
    """

    def constraint_sql(self, model, schema_editor):
        if schema_editor.connection.vendor == "mysql":
            return None
        return super().constraint_sql(model, schema_editor)

    def create_sql(self, model, schema_editor):
        if schema_editor.connection.vendor == "mysql":
            return None
        return super().create_sql(model, schema_editor)

    def remove_sql(self, model, schema_editor):
        if schema_editor.connection.vendor == "mysql":
            return None
        return super().remove_sql(model, schema_editor)
