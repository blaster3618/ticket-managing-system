from django.db import migrations


# Individual Django FKs retain their deletion behavior; these enforce agreement.
RELATIONSHIPS = [
    ('tickets_ticket', 'ticket_entity_group_fk', 'entity_id, company_id', 'accounts_entity', 'id, company_id'),
    ('tickets_attachment', 'attachment_message_ticket_fk', 'message_id, ticket_id', 'tickets_message', 'id, ticket_id'),
    ('mail_integration_outboundmail', 'outbound_message_ticket_fk', 'message_id, ticket_id', 'tickets_message', 'id, ticket_id'),
    ('mail_integration_outboundmail', 'outbound_event_ticket_fk', 'event_id, ticket_id', 'tickets_ticketevent', 'id, ticket_id'),
    ('mail_integration_inboundmail', 'inbound_message_ticket_fk', 'message_id, ticket_id', 'tickets_message', 'id, ticket_id'),
]


def add_constraints(apps, schema_editor):
    # SQLite is only a lightweight test backend; PostgreSQL integration tests cover these FKs.
    if schema_editor.connection.vendor != 'postgresql':
        return
    for table, name, columns, parent, parent_columns in RELATIONSHIPS:
        schema_editor.execute(
            f'ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY ({columns}) '
            f'REFERENCES {parent} ({parent_columns}) DEFERRABLE INITIALLY DEFERRED NOT VALID'
        )
    for table, name, *_ in RELATIONSHIPS:
        schema_editor.execute(f'ALTER TABLE {table} VALIDATE CONSTRAINT {name}')


def remove_constraints(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    for table, name, *_ in reversed(RELATIONSHIPS):
        schema_editor.execute(f'ALTER TABLE {table} DROP CONSTRAINT {name}')


class Migration(migrations.Migration):
    dependencies = [
        ('mail_integration', '0004_inboundmail_inbound_message_has_ticket_and_more'),
        ('tickets', '0029_message_message_id_ticket_uniq_and_more'),
        ('accounts', '0015_entity_entity_id_group_uniq_and_more'),
    ]
    operations = [migrations.RunPython(add_constraints, remove_constraints)]
