from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("leads", "0013_lead_search_trigram_indexes"),
    ]

    operations = [
        migrations.AddField(
            model_name="djangoleadmodel",
            name="whatsapp_conversation_id",
            field=models.CharField(
                blank=True, db_index=True, max_length=64, null=True
            ),
        ),
        migrations.AddField(
            model_name="djangoleadmodel",
            name="first_contacted_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="djangoleadmodel",
            name="name_pending",
            field=models.BooleanField(default=False),
        ),
    ]
