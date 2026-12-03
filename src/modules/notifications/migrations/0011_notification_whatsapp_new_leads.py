from django.db import migrations, models


class Migration(migrations.Migration):
    """Notifications can report that a WhatsApp sync found new leads.

    Adds the ``WHATSAPP_NEW_LEADS`` choice. Only the allowed values change, so
    there is no table change and nothing to backfill.
    """

    dependencies = [
        ("notifications", "0010_notification_lead_import_undone"),
    ]

    operations = [
        migrations.AlterField(
            model_name="djangonotificationmodel",
            name="notification_type",
            field=models.CharField(
                choices=[
                    ("REMINDER", "REMINDER"),
                    ("TASK_DUE_ONE_DAY", "TASK_DUE_ONE_DAY"),
                    ("TASK_DUE_TODAY", "TASK_DUE_TODAY"),
                    ("MEETING_ONE_DAY", "MEETING_ONE_DAY"),
                    ("MEETING_TODAY", "MEETING_TODAY"),
                    ("LEAD_IMPORT_FINISHED", "LEAD_IMPORT_FINISHED"),
                    ("LEAD_IMPORT_UNDONE", "LEAD_IMPORT_UNDONE"),
                    ("WHATSAPP_NEW_LEADS", "WHATSAPP_NEW_LEADS"),
                ],
                max_length=30,
            ),
        ),
    ]
