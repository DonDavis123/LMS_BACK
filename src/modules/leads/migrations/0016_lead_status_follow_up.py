from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("leads", "0015_lead_next_action_due"),
    ]

    operations = [
        migrations.AddField(
            model_name="djangoleadmodel",
            name="status_follow_up_note",
            field=models.TextField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="djangoleadmodel",
            name="status_follow_up_due_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="djangoleadmodel",
            name="status_follow_up_set_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
