import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0010_user_email_change_token_user_pending_email")]

    operations = [
        migrations.CreateModel(
            name="Entity",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=200)),
                ("active", models.BooleanField(default=True)),
                ("company", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="entities", to="accounts.company")),
            ],
            options={
                "verbose_name_plural": "entities",
                "ordering": ["company__name", "name", "pk"],
                "constraints": [models.UniqueConstraint(fields=("company", "name"), name="entity_company_name_unique")],
            },
        ),
        migrations.AddField(
            model_name="user",
            name="allowed_entities",
            field=models.ManyToManyField(blank=True, related_name="authorised_users", to="accounts.entity"),
        ),
    ]
