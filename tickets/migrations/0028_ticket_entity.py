import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0011_entity_user_allowed_entities"),
        ("tickets", "0027_snapshot_ticket_contact_email"),
    ]

    operations = [
        migrations.AddField(
            model_name="ticket", name="entity",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="tickets", to="accounts.entity"),
        ),
        migrations.AddField(
            model_name="ticket", name="entity_name_at_submission",
            field=models.CharField(blank=True, max_length=200),
        ),
    ]
