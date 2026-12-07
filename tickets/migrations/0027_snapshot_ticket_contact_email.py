from django.db import migrations


def snapshot_contact_email(apps, schema_editor):
    Ticket = apps.get_model('tickets', 'Ticket')
    tickets = Ticket.objects.using(schema_editor.connection.alias)
    for ticket in tickets.exclude(contact_details__has_key='email').select_related('requester').iterator():
        tickets.filter(pk=ticket.pk).update(
            contact_details={**ticket.contact_details, 'email': ticket.requester.email})


class Migration(migrations.Migration):
    dependencies = [('tickets', '0026_casepolicy_reminder_stage2_days_and_more')]

    operations = [migrations.RunPython(snapshot_contact_email, migrations.RunPython.noop)]
