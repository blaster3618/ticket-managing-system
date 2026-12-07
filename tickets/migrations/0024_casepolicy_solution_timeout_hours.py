from django.db import migrations, models


def days_to_hours(apps, schema_editor):
    CasePolicy = apps.get_model("tickets", "CasePolicy")
    CasePolicy.objects.using(schema_editor.connection.alias).filter(
        solution_timeout_hours__isnull=False
    ).update(solution_timeout_hours=models.F("solution_timeout_hours") * 24)


def hours_to_days(apps, schema_editor):
    CasePolicy = apps.get_model("tickets", "CasePolicy")
    CasePolicy.objects.using(schema_editor.connection.alias).filter(
        solution_timeout_hours__isnull=False
    ).update(solution_timeout_hours=models.F("solution_timeout_hours") / 24)


class Migration(migrations.Migration):
    dependencies = [
        ("tickets", "0023_standardise_status_labels"),
    ]

    operations = [
        migrations.RenameField(
            model_name="casepolicy",
            old_name="solution_timeout_days",
            new_name="solution_timeout_hours",
        ),
        migrations.RunPython(days_to_hours, hours_to_days),
    ]
