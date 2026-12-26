from django.db import migrations, models


def delete_employer_links(apps, schema_editor):
    """Results for employers are no longer made or read. Delete any with their measurements.

    The two sides never shared a measurement, so no worker loses one.
    """

    links = apps.get_model("recommendations", "CommuteUse").objects.filter(context="employer")
    routes = apps.get_model("recommendations", "CachedRoute").objects
    routes.filter(key__in=links.values("key")).delete()
    links.delete()


class Migration(migrations.Migration):

    dependencies = [
        ("recommendations", "0007_delete_employer_commute_label"),
    ]

    operations = [
        migrations.RunPython(delete_employer_links, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="commuteuse",
            name="context",
            field=models.CharField(choices=[("worker", "Worker")], max_length=8),
        ),
    ]
