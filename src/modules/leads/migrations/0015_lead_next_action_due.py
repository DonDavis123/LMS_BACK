from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):

    dependencies = [
        ("leads", "0014_lead_whatsapp_fields"),
    ]

    operations = [
        migrations.AddField(
            model_name="djangoleadmodel",
            name="next_action_due_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="djangoleadmodel",
            name="next_action_notified_for",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddIndex(
            model_name="djangoleadmodel",
            index=models.Index(
                condition=Q(next_action_due_at__isnull=False),
                fields=["company", "next_action_due_at"],
                name="leads_next_action_idx",
            ),
        ),
    ]
