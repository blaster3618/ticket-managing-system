from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0006_user_font_size")]

    operations = [
        migrations.AddField(
            model_name="company", name="photo",
            field=models.BinaryField(blank=True, default=bytes, editable=False),
        ),
    ]
