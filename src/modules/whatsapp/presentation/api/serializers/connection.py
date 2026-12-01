from rest_framework import serializers


class _OwnerSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    position = serializers.IntegerField()


class _ConnectionSerializer(serializers.Serializer):
    """Output. There is no key field at all: only ``has_key``."""

    is_enabled = serializers.BooleanField()
    is_paused = serializers.BooleanField()
    is_running = serializers.BooleanField()
    whatsapp_number = serializers.CharField()
    has_key = serializers.BooleanField()
    lead_source = serializers.CharField()
    default_status = serializers.CharField()
    assignment_mode = serializers.CharField()
    single_owner = _OwnerSerializer(allow_null=True)
    rotation_owners = _OwnerSerializer(many=True)
    is_configured = serializers.BooleanField()
    name_prefix = serializers.CharField()
    next_lead_number = serializers.IntegerField()
    first_import_confirmed_at = serializers.DateTimeField(allow_null=True)
    last_sync_at = serializers.DateTimeField(allow_null=True)
    last_sync_status = serializers.CharField()
    last_sync_summary = serializers.DictField()
    created_at = serializers.DateTimeField(allow_null=True)
    updated_at = serializers.DateTimeField(allow_null=True)


class OperatorConnectionSerializer(_ConnectionSerializer):
    provider_base_url = serializers.CharField()


class CompanyConnectionSerializer(_ConnectionSerializer):
    """What the company sees: no provider address."""


class OperatorUpdateSerializer(serializers.Serializer):
    provider_base_url = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, max_length=255
    )
    api_key = serializers.CharField(
        required=False, write_only=True, allow_blank=True, max_length=512
    )
    whatsapp_number = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, max_length=40
    )
    is_enabled = serializers.BooleanField(required=False)


class RotateKeySerializer(serializers.Serializer):
    api_key = serializers.CharField(write_only=True, allow_blank=True, max_length=512)


class CompanyUpdateSerializer(serializers.Serializer):
    is_paused = serializers.BooleanField(required=False)
    lead_source = serializers.CharField(required=False, allow_blank=True, max_length=200)
    name_prefix = serializers.CharField(required=False, allow_blank=True, max_length=200)
    default_status = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, max_length=200
    )
    assignment_mode = serializers.CharField(required=False, max_length=20)
    single_owner_id = serializers.UUIDField(required=False, allow_null=True)
    rotation_owner_ids = serializers.ListField(
        child=serializers.UUIDField(), required=False, max_length=200
    )


class TestResultSerializer(serializers.Serializer):
    ok = serializers.BooleanField()
    total_chats = serializers.IntegerField(allow_null=True)
    message = serializers.CharField()


class SyncLogSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    started_at = serializers.DateTimeField()
    finished_at = serializers.DateTimeField(allow_null=True)
    status = serializers.CharField()
    found = serializers.IntegerField()
    created = serializers.IntegerField()
    updated = serializers.IntegerField()
    skipped_clients = serializers.IntegerField()
    possible_merges = serializers.IntegerField()
    failed = serializers.IntegerField()
    error_message = serializers.CharField(allow_blank=True)


class FirstImportPreviewSerializer(serializers.Serializer):
    found = serializers.IntegerField()
    would_create = serializers.IntegerField()
    clients = serializers.IntegerField()
    possible_merges = serializers.IntegerField()
    invalid = serializers.IntegerField()
    generated_at = serializers.CharField()
