from django.db import migrations

# SAP Help: Main Menu: Modules Tab (Business One). These are editable starting choices.
MODULES = ["Administration", "Financials", "Sales Opportunities", "Sales – A/R",
           "Purchasing – A/P", "Business Partners", "Banking", "Inventory",
           "Production", "MRP (Material Requirements Planning)", "Service",
           "Human Resources", "Reports"]


def seed_modules(apps, schema_editor):
    Component = apps.get_model("tickets", "Component")
    choices = Component.objects.using(schema_editor.connection.alias)
    for order, name in enumerate(MODULES, start=1):
        if not choices.filter(name__iexact=name).exists():
            choices.create(name=name, sort_order=order * 10)


class Migration(migrations.Migration):
    dependencies = [("tickets", "0006_alter_ticket_category")]
    operations = [migrations.RunPython(seed_modules, migrations.RunPython.noop)]
