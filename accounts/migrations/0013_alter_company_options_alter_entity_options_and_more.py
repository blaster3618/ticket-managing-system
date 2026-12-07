import django.db.models.deletion
from django.db import migrations, models


PERMISSION_LABELS = {
    "company": {
        "add_company": ("Can add company", "Can add group"),
        "change_company": ("Can change company", "Can change group"),
        "delete_company": ("Can delete company", "Can delete group"),
        "view_company": ("Can view company", "Can view group"),
    },
    "entity": {
        "add_entity": ("Can add entity", "Can add company"),
        "change_entity": ("Can change entity", "Can change company"),
        "delete_entity": ("Can delete entity", "Can delete company"),
        "view_entity": ("Can view entity", "Can view company"),
    },
}


def relabel_permissions(apps, schema_editor, reverse=False):
    Permission = apps.get_model("auth", "Permission")
    for model_name, permissions in PERMISSION_LABELS.items():
        for codename, labels in permissions.items():
            old, new = labels
            if reverse:
                old, new = new, old
            Permission.objects.filter(
                content_type__app_label="accounts",
                content_type__model=model_name,
                codename=codename,
            ).update(name=new)


def relabel_permissions_forward(apps, schema_editor):
    relabel_permissions(apps, schema_editor)


def relabel_permissions_backward(apps, schema_editor):
    relabel_permissions(apps, schema_editor, reverse=True)


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0012_user_allowed_companies"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="company",
            options={"verbose_name": "group", "verbose_name_plural": "groups"},
        ),
        migrations.AlterModelOptions(
            name="entity",
            options={
                "ordering": ["company__name", "name", "pk"],
                "verbose_name": "company",
                "verbose_name_plural": "companies",
            },
        ),
        migrations.AlterField(
            model_name="company",
            name="name",
            field=models.CharField(max_length=200, unique=True, verbose_name="group name"),
        ),
        migrations.AlterField(
            model_name="company",
            name="photo",
            field=models.BinaryField(blank=True, default=bytes, verbose_name="group photo"),
        ),
        migrations.AlterField(
            model_name="entity",
            name="company",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="entities",
                to="accounts.company",
                verbose_name="group",
            ),
        ),
        migrations.AlterField(
            model_name="entity",
            name="name",
            field=models.CharField(max_length=200, verbose_name="company name"),
        ),
        migrations.AlterField(
            model_name="user",
            name="company",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                to="accounts.company",
                verbose_name="group",
            ),
        ),
        migrations.RunPython(relabel_permissions_forward, relabel_permissions_backward),
    ]
