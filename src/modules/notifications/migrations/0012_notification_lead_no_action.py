from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    """Lead no-action notifications.

    Adds the ``LEAD_NO_ACTION`` / ``LEAD_NO_ACTION_DIGEST`` choices, the plain
    ``lead_id`` column and a unique constraint of one alert per lead, deadline
    and user.
    """

    dependencies = [
        ("notifications", "0011_notification_whatsapp_new_leads"),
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
                    ("LEAD_NO_ACTION", "LEAD_NO_ACTION"),
                    ("LEAD_NO_ACTION_DIGEST", "LEAD_NO_ACTION_DIGEST"),
                ],
                max_length=30,
            ),
        ),
        migrations.AddField(
            model_name="djangonotificationmodel",
            name="lead_id",
            field=models.UUIDField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name="djangonotificationmodel",
            constraint=models.UniqueConstraint(
                condition=Q(lead_id__isnull=False),
                fields=("notification_type", "lead_id", "scheduled_for", "user"),
                name="notification_lead_no_action_unique",
            ),
        ),
    ]
