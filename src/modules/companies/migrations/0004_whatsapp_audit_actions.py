from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("companies", "0003_platform_audit_log"),
    ]

    operations = [
        migrations.AlterField(
            model_name="platformauditlogmodel",
            name="action",
            field=models.CharField(
                choices=[
                    ("COMPANY_CREATED", "Company created"),
                    ("COMPANY_UPDATED", "Company updated"),
                    ("COMPANY_SUSPENDED", "Company suspended"),
                    ("COMPANY_ACTIVATED", "Company activated"),
                    ("COMPANY_USER_CREATED", "Company user created"),
                    (
                        "COMPANY_USER_PASSWORD_RESET",
                        "Company user password reset",
                    ),
                    ("COMPANY_USER_BLOCKED", "Company user blocked"),
                    ("COMPANY_USER_UNBLOCKED", "Company user unblocked"),
                    (
                        "WHATSAPP_CONNECTION_UPDATED",
                        "WhatsApp connection updated",
                    ),
                    (
                        "WHATSAPP_CONNECTION_TESTED",
                        "WhatsApp connection tested",
                    ),
                    ("WHATSAPP_KEY_ROTATED", "WhatsApp key rotated"),
                ],
                max_length=50,
            ),
        ),
    ]
