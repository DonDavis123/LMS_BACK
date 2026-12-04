from django.db import migrations, models
from django.db.models.functions import Lower

MODULE = "leads"
FIELD = "lead_status"
STOPPING = ["junk lead", "lost lead", "not qualified", "closed"]


def flag_existing_options(apps, schema_editor):
    """Flag the four built-in "dead" statuses on every company's existing options."""
    Option = apps.get_model("picklists", "DjangoPicklistOptionModel")
    Option.objects.filter(module=MODULE, field=FIELD).annotate(
        value_lower=Lower("value")
    ).filter(value_lower__in=STOPPING).update(stops_inactivity_alerts=True)


class Migration(migrations.Migration):

    dependencies = [
        ("picklists", "0003_add_closed_lead_status"),
    ]

    operations = [
        migrations.AddField(
            model_name="djangopicklistoptionmodel",
            name="stops_inactivity_alerts",
            field=models.BooleanField(default=False),
        ),
        migrations.RunPython(flag_existing_options, migrations.RunPython.noop),
    ]
