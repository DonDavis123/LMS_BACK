from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("whatsapp", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="djangowhatsappconnectionmodel",
            name="sync_started_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
