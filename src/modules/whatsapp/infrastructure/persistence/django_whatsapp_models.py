import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class DjangoWhatsappConnectionModel(models.Model):
    """A company's own WhatsApp provider account (exactly one per company)."""

    class AssignmentMode(models.TextChoices):
        SINGLE_OWNER = "SINGLE_OWNER", "Single owner"
        ROTATION = "ROTATION", "Rotation"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    company = models.OneToOneField(
        "companies.DjangoCompanyModel",
        on_delete=models.CASCADE,
        related_name="+",
    )

    # Switched on by the platform operator.
    is_enabled = models.BooleanField(default=False)
    # Switched by the company SUPERADMIN; only meaningful while enabled.
    is_paused = models.BooleanField(default=False)

    provider_base_url = models.CharField(max_length=255, blank=True, default="")
    # Fernet token. The plain key is never stored.
    api_key_encrypted = models.TextField(blank=True, default="")
    # sha256 hex of the plain key. UNIQUE: one provider key links to one
    # company. NULL (not "") when there is no key, so rows without a key
    # never collide.
    api_key_fingerprint = models.CharField(
        max_length=64, unique=True, null=True, blank=True
    )
    whatsapp_number = models.CharField(max_length=20, blank=True, default="")

    lead_source = models.CharField(max_length=100, default="WhatsApp")
    default_status = models.CharField(max_length=100, blank=True, default="")

    assignment_mode = models.CharField(
        max_length=20,
        choices=AssignmentMode.choices,
        default=AssignmentMode.SINGLE_OWNER,
    )
    single_owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    rotation_owners = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        through="DjangoWhatsappRotationOwnerModel",
        related_name="+",
    )
    last_assigned_position = models.PositiveIntegerField(null=True, blank=True)

    name_prefix = models.CharField(max_length=60, default="WhatsApp Lead")
    next_lead_number = models.PositiveIntegerField(default=1)

    first_import_confirmed_at = models.DateTimeField(null=True, blank=True)
    last_sync_at = models.DateTimeField(null=True, blank=True)
    last_sync_status = models.CharField(max_length=20, blank=True, default="")
    last_sync_summary = models.JSONField(default=dict, blank=True)
    # Sync lease: set while a sync runs; a stale value (older than the lease
    # age) means the run died and another may start.
    sync_started_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "whatsapp_connections"

    def __str__(self):
        return f"WhatsApp connection of company {self.company_id}"


class DjangoWhatsappRotationOwnerModel(models.Model):
    """One owner in a connection's rotation, with its place in the order."""

    connection = models.ForeignKey(
        DjangoWhatsappConnectionModel,
        on_delete=models.CASCADE,
        related_name="rotation_entries",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="+",
    )
    position = models.PositiveIntegerField()

    class Meta:
        db_table = "whatsapp_rotation_owners"
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(
                fields=["connection", "user"],
                name="uniq_wa_rotation_user",
            ),
        ]


class DjangoWhatsappChatModel(models.Model):
    """A chat in the holding inbox, waiting to be approved into a Lead."""

    class State(models.TextChoices):
        PENDING = "PENDING", "Pending"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"
        MERGED = "MERGED", "Merged"
        CLIENT = "CLIENT", "Client"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    company = models.ForeignKey(
        "companies.DjangoCompanyModel",
        on_delete=models.CASCADE,
        related_name="+",
    )
    connection = models.ForeignKey(
        DjangoWhatsappConnectionModel,
        on_delete=models.CASCADE,
        related_name="chats",
    )

    conversation_id = models.CharField(max_length=64)
    phone_e164 = models.CharField(max_length=20, db_index=True)

    first_message = models.TextField(blank=True, default="")
    first_message_at = models.DateTimeField(null=True, blank=True)
    last_message = models.TextField(blank=True, default="")
    last_message_at = models.DateTimeField(null=True, blank=True)

    temp_name = models.CharField(max_length=255, blank=True, default="")
    number = models.PositiveIntegerField(default=0)

    state = models.CharField(
        max_length=20, choices=State.choices, default=State.PENDING
    )
    reject_reason = models.CharField(max_length=50, blank=True, default="")
    reject_note = models.TextField(blank=True, default="")

    matched_record_type = models.CharField(max_length=30, blank=True, default="")
    matched_record_id = models.UUIDField(null=True, blank=True)

    lead = models.ForeignKey(
        "leads.DjangoLeadModel",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)

    batch_id = models.UUIDField(null=True, blank=True, db_index=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "whatsapp_chats"
        constraints = [
            models.UniqueConstraint(
                fields=["company", "conversation_id"],
                name="uniq_wa_chat_company_conv",
            ),
        ]
        indexes = [
            models.Index(
                fields=["company", "state", "first_message_at"],
                name="wa_chat_co_state_first_idx",
            ),
        ]


class DjangoWhatsappSyncLogModel(models.Model):
    class Status(models.TextChoices):
        SUCCESS = "SUCCESS", "Success"
        PARTIAL = "PARTIAL", "Partial"
        FAILED = "FAILED", "Failed"
        PREVIEW = "PREVIEW", "Preview"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    company = models.ForeignKey(
        "companies.DjangoCompanyModel",
        on_delete=models.CASCADE,
        related_name="+",
    )
    connection = models.ForeignKey(
        DjangoWhatsappConnectionModel,
        on_delete=models.CASCADE,
        related_name="sync_logs",
    )

    started_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices)

    found = models.PositiveIntegerField(default=0)
    created = models.PositiveIntegerField(default=0)
    updated = models.PositiveIntegerField(default=0)
    skipped_clients = models.PositiveIntegerField(default=0)
    possible_merges = models.PositiveIntegerField(default=0)
    failed = models.PositiveIntegerField(default=0)
    error_message = models.TextField(blank=True, default="")

    class Meta:
        db_table = "whatsapp_sync_logs"
        ordering = ["-started_at"]
        indexes = [
            models.Index(
                fields=["company", "started_at"],
                name="wa_synclog_co_started_idx",
            ),
        ]


class DjangoWhatsappBulkBatchModel(models.Model):
    class Action(models.TextChoices):
        APPROVE = "APPROVE", "Approve"
        REJECT = "REJECT", "Reject"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    company = models.ForeignKey(
        "companies.DjangoCompanyModel",
        on_delete=models.CASCADE,
        related_name="+",
    )
    action = models.CharField(max_length=20, choices=Action.choices)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    filter_snapshot = models.JSONField(default=dict, blank=True)
    counts = models.JSONField(default=dict, blank=True)
    undone_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "whatsapp_bulk_batches"
