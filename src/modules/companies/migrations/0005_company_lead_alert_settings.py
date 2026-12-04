from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("companies", "0004_whatsapp_audit_actions"),
    ]

    operations = [
        migrations.AddField(
            model_name="djangocompanymodel",
            name="lead_no_action_hours",
            field=models.PositiveIntegerField(default=24),
        ),
        migrations.AddField(
            model_name="djangocompanymodel",
            name="lead_stale_days",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
    ]
