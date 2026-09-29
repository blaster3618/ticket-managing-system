from django.db import migrations

def seed_choices(apps, schema_editor):
    Category = apps.get_model("tickets", "Category")
    Component = apps.get_model("tickets", "Component")
    for name in ["Account/access", "Technical issue", "Billing/payment", "General enquiry", "Other"]:
        Category.objects.get_or_create(name=name)
    Component.objects.get_or_create(name="General / Not sure", defaults={"is_fallback": True})
    apps.get_model("auth", "Group").objects.get_or_create(name="Support")

class Migration(migrations.Migration):
    dependencies = [("tickets", "0001_initial")]
    operations = [migrations.RunPython(seed_choices, migrations.RunPython.noop)]
