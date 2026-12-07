from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('mail_integration', '0001_initial')]
    operations = [migrations.AddField(
        model_name='mailboxcursor', name='seen_uids',
        field=models.JSONField(default=list, blank=True),
    )]
