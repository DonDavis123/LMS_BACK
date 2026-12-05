from django.db import migrations, models

MODULE = "leads"
FIELD = "lead_status"
SYSTEM_VALUE = "None"


def require_due_date_on_existing_statuses(apps, schema_editor):
    """Existing working statuses ask for a due date; "dead" ones and "None" do not."""
    Option = apps.get_model("picklists", "DjangoPicklistOptionModel")
    Option.objects.filter(module=MODULE, field=FIELD).exclude(
        stops_inactivity_alerts=True
    ).exclude(is_system=True).exclude(value=SYSTEM_VALUE).update(requires_due_date=True)


class Migration(migrations.Migration):

    dependencies = [
        ("picklists", "0004_picklistoption_stops_inactivity_alerts"),
    ]

    operations = [
        migrations.AddField(
            model_name="djangopicklistoptionmodel",
            name="requires_due_date",
            field=models.BooleanField(default=False),
        ),
        migrations.RunPython(
            require_due_date_on_existing_statuses, migrations.RunPython.noop
        ),
    ]
