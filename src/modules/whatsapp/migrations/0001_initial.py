import uuid

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("companies", "0003_platform_audit_log"),
        ("leads", "0014_lead_whatsapp_fields"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="DjangoWhatsappConnectionModel",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("is_enabled", models.BooleanField(default=False)),
                ("is_paused", models.BooleanField(default=False)),
                (
                    "provider_base_url",
                    models.CharField(blank=True, default="", max_length=255),
                ),
                ("api_key_encrypted", models.TextField(blank=True, default="")),
                (
                    "api_key_fingerprint",
                    models.CharField(
                        blank=True, max_length=64, null=True, unique=True
                    ),
                ),
                (
                    "whatsapp_number",
                    models.CharField(blank=True, default="", max_length=20),
                ),
                (
                    "lead_source",
                    models.CharField(default="WhatsApp", max_length=100),
                ),
                (
                    "default_status",
                    models.CharField(blank=True, default="", max_length=100),
                ),
                (
                    "assignment_mode",
                    models.CharField(
                        choices=[
                            ("SINGLE_OWNER", "Single owner"),
                            ("ROTATION", "Rotation"),
                        ],
                        default="SINGLE_OWNER",
                        max_length=20,
                    ),
                ),
                (
                    "last_assigned_position",
                    models.PositiveIntegerField(blank=True, null=True),
                ),
                (
                    "name_prefix",
                    models.CharField(default="WhatsApp Lead", max_length=60),
                ),
                ("next_lead_number", models.PositiveIntegerField(default=1)),
                (
                    "first_import_confirmed_at",
                    models.DateTimeField(blank=True, null=True),
                ),
                ("last_sync_at", models.DateTimeField(blank=True, null=True)),
                (
                    "last_sync_status",
                    models.CharField(blank=True, default="", max_length=20),
                ),
                (
                    "last_sync_summary",
                    models.JSONField(blank=True, default=dict),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "company",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="+",
                        to="companies.djangocompanymodel",
                    ),
                ),
                (
                    "single_owner",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={"db_table": "whatsapp_connections"},
        ),
        migrations.CreateModel(
            name="DjangoWhatsappRotationOwnerModel",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("position", models.PositiveIntegerField()),
                (
                    "connection",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="rotation_entries",
                        to="whatsapp.djangowhatsappconnectionmodel",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "whatsapp_rotation_owners",
                "ordering": ["position"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("connection", "user"),
                        name="uniq_wa_rotation_user",
                    )
                ],
            },
        ),
        migrations.AddField(
            model_name="djangowhatsappconnectionmodel",
            name="rotation_owners",
            field=models.ManyToManyField(
                related_name="+",
                through="whatsapp.DjangoWhatsappRotationOwnerModel",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.CreateModel(
            name="DjangoWhatsappChatModel",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("conversation_id", models.CharField(max_length=64)),
                (
                    "phone_e164",
                    models.CharField(db_index=True, max_length=20),
                ),
                ("first_message", models.TextField(blank=True, default="")),
                (
                    "first_message_at",
                    models.DateTimeField(blank=True, null=True),
                ),
                ("last_message", models.TextField(blank=True, default="")),
                (
                    "last_message_at",
                    models.DateTimeField(blank=True, null=True),
                ),
                (
                    "temp_name",
                    models.CharField(blank=True, default="", max_length=255),
                ),
                ("number", models.PositiveIntegerField(default=0)),
                (
                    "state",
                    models.CharField(
                        choices=[
                            ("PENDING", "Pending"),
                            ("APPROVED", "Approved"),
                            ("REJECTED", "Rejected"),
                            ("MERGED", "Merged"),
                            ("CLIENT", "Client"),
                        ],
                        default="PENDING",
                        max_length=20,
                    ),
                ),
                (
                    "reject_reason",
                    models.CharField(blank=True, default="", max_length=50),
                ),
                ("reject_note", models.TextField(blank=True, default="")),
                (
                    "matched_record_type",
                    models.CharField(blank=True, default="", max_length=30),
                ),
                ("matched_record_id", models.UUIDField(blank=True, null=True)),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                (
                    "batch_id",
                    models.UUIDField(blank=True, db_index=True, null=True),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "company",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="+",
                        to="companies.djangocompanymodel",
                    ),
                ),
                (
                    "connection",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="chats",
                        to="whatsapp.djangowhatsappconnectionmodel",
                    ),
                ),
                (
                    "lead",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to="leads.djangoleadmodel",
                    ),
                ),
                (
                    "reviewed_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "whatsapp_chats",
                "indexes": [
                    models.Index(
                        fields=["company", "state", "first_message_at"],
                        name="wa_chat_co_state_first_idx",
                    )
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("company", "conversation_id"),
                        name="uniq_wa_chat_company_conv",
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="DjangoWhatsappSyncLogModel",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                (
                    "started_at",
                    models.DateTimeField(default=django.utils.timezone.now),
                ),
                ("finished_at", models.DateTimeField(blank=True, null=True)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("SUCCESS", "Success"),
                            ("PARTIAL", "Partial"),
                            ("FAILED", "Failed"),
                            ("PREVIEW", "Preview"),
                        ],
                        max_length=20,
                    ),
                ),
                ("found", models.PositiveIntegerField(default=0)),
                ("created", models.PositiveIntegerField(default=0)),
                ("updated", models.PositiveIntegerField(default=0)),
                ("skipped_clients", models.PositiveIntegerField(default=0)),
                ("possible_merges", models.PositiveIntegerField(default=0)),
                ("failed", models.PositiveIntegerField(default=0)),
                ("error_message", models.TextField(blank=True, default="")),
                (
                    "company",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="+",
                        to="companies.djangocompanymodel",
                    ),
                ),
                (
                    "connection",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="sync_logs",
                        to="whatsapp.djangowhatsappconnectionmodel",
                    ),
                ),
            ],
            options={
                "db_table": "whatsapp_sync_logs",
                "ordering": ["-started_at"],
                "indexes": [
                    models.Index(
                        fields=["company", "started_at"],
                        name="wa_synclog_co_started_idx",
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="DjangoWhatsappBulkBatchModel",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                (
                    "action",
                    models.CharField(
                        choices=[("APPROVE", "Approve"), ("REJECT", "Reject")],
                        max_length=20,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "filter_snapshot",
                    models.JSONField(blank=True, default=dict),
                ),
                ("counts", models.JSONField(blank=True, default=dict)),
                ("undone_at", models.DateTimeField(blank=True, null=True)),
                (
                    "actor",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "company",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="+",
                        to="companies.djangocompanymodel",
                    ),
                ),
            ],
            options={"db_table": "whatsapp_bulk_batches"},
        ),
    ]
