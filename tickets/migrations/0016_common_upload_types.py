from django.db import migrations


def expand_defaults(apps, schema_editor):
    Policy = apps.get_model("tickets", "UploadPolicy")
    for policy in Policy.objects.all():
        if set(policy.allowed_types) == {"png", "jpeg", "pdf", "txt"}:
            policy.allowed_types = ["png", "jpeg", "pdf", "txt", "images", "word", "excel", "powerpoint", "opendocument", "data", "archives", "audio", "video"]
            policy.version += 1
            policy.save(update_fields=["allowed_types", "version"])


class Migration(migrations.Migration):
    dependencies = [("tickets", "0015_uploadpolicy_ticket_upload_policy_override")]
    operations = [migrations.RunPython(expand_defaults, migrations.RunPython.noop)]
