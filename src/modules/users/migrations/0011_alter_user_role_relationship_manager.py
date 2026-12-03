from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("users", "0010_user_list_indexes"),
    ]

    operations = [
        migrations.AlterField(
            model_name="user",
            name="role",
            field=models.CharField(
                choices=[
                    ("SUPERADMIN", "Superadmin"),
                    ("ADMIN", "Admin"),
                    ("SALES_MANAGER", "Sales Manager"),
                    ("SALES_EXECUTIVE", "Sales Executive"),
                    ("RELATIONSHIP_MANAGER", "Relationship Manager"),
                    ("PLATFORM_SUPERADMIN", "Platform Superadmin"),
                ],
                default="ADMIN",
                max_length=30,
            ),
        ),
    ]
