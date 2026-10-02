from django.db import migrations, models


def migrate_statuses(apps, schema_editor):
    Ticket = apps.get_model('tickets', 'Ticket')
    cases = Ticket.objects.using(schema_editor.connection.alias)
    for old, new in [('new', 'pending_support'), ('in_progress', 'pending_support'),
                     ('waiting_third_party', 'pending_support'), ('waiting_requester', 'pending_customer'),
                     ('resolved', 'solution_given')]:
        cases.filter(status=old).update(status=new)
    cases.filter(status='pending_support', unanswered_since__isnull=True).update(unanswered_since=models.F('public_updated_at'))
    cases.exclude(status='pending_support').update(unanswered_since=None)


class Migration(migrations.Migration):
    dependencies = [('tickets', '0019_casepolicy_ticket_solution_expires_at_and_more')]
    operations = [migrations.RunPython(migrate_statuses)]
