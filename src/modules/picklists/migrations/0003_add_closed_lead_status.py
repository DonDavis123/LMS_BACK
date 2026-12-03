from django.db import migrations
from django.db.models import Max
from django.db.models.functions import Lower

MODULE = "leads"
FIELD = "lead_status"
VALUE = "Closed"


def add_closed_status(apps, schema_editor):
    """Give every company that already has Lead Status options a "Closed" one.

    Companies with no Lead Status options yet need nothing: the built-in list
    (which now contains "Closed") is seeded the first time they are read.
    """
    Option = apps.get_model("picklists", "DjangoPicklistOptionModel")

    company_ids = (
        Option.objects.filter(module=MODULE, field=FIELD)
        .values_list("company_id", flat=True)
        .distinct()
    )
    for company_id in company_ids:
        options = Option.objects.filter(
            company_id=company_id, module=MODULE, field=FIELD
        )
        # Already there (e.g. an admin created it by hand): leave it alone.
        if options.annotate(value_lower=Lower("value")).filter(
            value_lower=VALUE.lower()
        ).exists():
            continue
        highest = options.aggregate(highest=Max("sort_order"))["highest"]
        Option.objects.create(
            company_id=company_id,
            module=MODULE,
            field=FIELD,
            value=VALUE,
            sort_order=0 if highest is None else highest + 1,
            is_active=True,
            is_system=False,
        )


def remove_closed_status(apps, schema_editor):
    Option = apps.get_model("picklists", "DjangoPicklistOptionModel")
    Option.objects.filter(module=MODULE, field=FIELD, value=VALUE).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("picklists", "0002_picklistoption_color"),
    ]

    operations = [
        migrations.RunPython(add_closed_status, remove_closed_status),
    ]
