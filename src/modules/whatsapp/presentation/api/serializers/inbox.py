from rest_framework import serializers

from src.modules.whatsapp.application.dto.inbox_dto import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    ApproveSettings,
    InboxFilters,
    InboxQuery,
)
from src.modules.whatsapp.domain.entities.whatsapp_chat import ChatState


class InboxFiltersSerializer(serializers.Serializer):
    """The filters shared by the list and by "select all matching"."""

    search = serializers.CharField(required=False, allow_blank=True, max_length=200)
    date_from = serializers.DateField(required=False, allow_null=True)
    date_to = serializers.DateField(required=False, allow_null=True)
    possible_duplicate = serializers.BooleanField(required=False, default=False)
    keyword = serializers.CharField(required=False, allow_blank=True, max_length=100)

    def validate(self, attrs):
        date_from, date_to = attrs.get("date_from"), attrs.get("date_to")
        if date_from and date_to and date_from > date_to:
            raise serializers.ValidationError(
                {"date_from": "date_from must not be after date_to."}
            )
        return attrs

    def to_filters(self, state: ChatState | None = None) -> InboxFilters:
        data = self.validated_data
        return InboxFilters(
            state=state,
            search=data.get("search", ""),
            date_from=data.get("date_from"),
            date_to=data.get("date_to"),
            possible_duplicate=data.get("possible_duplicate", False),
            keyword=data.get("keyword", "").strip(),
        )


class InboxQuerySerializer(InboxFiltersSerializer):
    state = serializers.CharField(required=False, allow_blank=True)
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(
        required=False, min_value=1, default=DEFAULT_PAGE_SIZE
    )

    def validate_state(self, value):
        if not value:
            return None
        try:
            return ChatState(value.strip().upper())
        except ValueError:
            allowed = ", ".join(state.value.lower() for state in ChatState)
            raise serializers.ValidationError(f"state must be one of: {allowed}.")

    def to_query(self) -> InboxQuery:
        data = self.validated_data
        return InboxQuery(
            filters=self.to_filters(data.get("state")),
            page=data.get("page", 1),
            # Too big a page is clamped, not refused.
            page_size=min(data.get("page_size", DEFAULT_PAGE_SIZE), MAX_PAGE_SIZE),
        )


class KeywordOptionSerializer(serializers.Serializer):
    """Output: one chip of the keyword filter."""

    keyword = serializers.CharField()
    conversations = serializers.IntegerField()
    last_matched_at = serializers.DateTimeField(allow_null=True)


class _RecordSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField(allow_null=True)


class _MatchedRecordSerializer(_RecordSerializer):
    type = serializers.CharField()


class InboxRowSerializer(serializers.Serializer):
    """Output."""

    id = serializers.UUIDField()
    phone = serializers.CharField()
    first_message = serializers.CharField(allow_blank=True)
    first_message_at = serializers.DateTimeField(allow_null=True)
    last_message = serializers.CharField(allow_blank=True)
    last_message_at = serializers.DateTimeField(allow_null=True)
    temp_name = serializers.CharField(allow_blank=True)
    number = serializers.IntegerField()
    state = serializers.CharField()
    possible_duplicate = serializers.BooleanField()
    matched_record = _MatchedRecordSerializer(allow_null=True)
    lead = _RecordSerializer(allow_null=True)
    reject_reason = serializers.CharField(allow_blank=True)
    reject_note = serializers.CharField(allow_blank=True)
    reviewed_by = _RecordSerializer(allow_null=True)
    reviewed_at = serializers.DateTimeField(allow_null=True)
    batch_id = serializers.UUIDField(allow_null=True)


class ApproveBodySerializer(serializers.Serializer):
    name = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    owner_id = serializers.UUIDField(required=False, allow_null=True)
    lead_status = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    lead_source = serializers.CharField(required=False, allow_blank=True, allow_null=True)

    def to_settings(self) -> ApproveSettings:
        data = self.validated_data
        return ApproveSettings(
            name=data.get("name"),
            owner_id=data.get("owner_id"),
            lead_status=data.get("lead_status") or None,
            lead_source=data.get("lead_source") or None,
        )


class RejectBodySerializer(serializers.Serializer):
    reason = serializers.CharField()
    note = serializers.CharField(required=False, allow_blank=True, allow_null=True)


class MergeBodySerializer(serializers.Serializer):
    lead_id = serializers.UUIDField()
