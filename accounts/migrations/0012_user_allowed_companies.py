from django.db import migrations, models


def retain_company_grants(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    previous = User.allowed_entities.through.objects.using(schema_editor.connection.alias)
    grants = User.allowed_companies.through.objects.using(schema_editor.connection.alias)
    grants.bulk_create([
        User.allowed_companies.through(user_id=user_id, company_id=company_id)
        for user_id, company_id in previous.values_list("user_id", "entity__company_id").distinct()
    ], ignore_conflicts=True)


class Migration(migrations.Migration):
    dependencies = [("accounts", "0011_entity_user_allowed_entities")]

    operations = [
        migrations.AddField(
            model_name="user", name="allowed_companies",
            field=models.ManyToManyField(blank=True, related_name="authorised_users", to="accounts.company"),
        ),
        migrations.RunPython(retain_company_grants, migrations.RunPython.noop),
        migrations.RemoveField(model_name="user", name="allowed_entities"),
    ]
