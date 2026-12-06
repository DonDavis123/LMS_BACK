from rest_framework import serializers

from src.modules.whatsapp.application.dto.inbox_dto import BulkSelection, InboxFilters
from src.modules.whatsapp.application.use_cases.bulk_inbox import BulkSettings

from .inbox import InboxFiltersSerializer

MAX_IDS = 5000


class BulkSelectionSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=["approve", "reject"])
    ids = serializers.ListField(
        child=serializers.UUIDField(), required=False, max_length=MAX_IDS
    )
    select_all_matching = serializers.BooleanField(required=False, default=False)
    filters = InboxFiltersSerializer(required=False)
    excluded_ids = serializers.ListField(
        child=serializers.UUIDField(), required=False, max_length=MAX_IDS
    )

    def validate(self, attrs):
        if attrs.get("select_all_matching"):
            if attrs.get("ids"):
                raise serializers.ValidationError(
                    "Send either ids or select_all_matching, not both."
                )
        elif not attrs.get("ids"):
            raise serializers.ValidationError("ids cannot be empty.")
        return attrs

    def to_selection(self) -> BulkSelection:
        data = self.validated_data
        filters = data.get("filters") or {}
        select_all = data.get("select_all_matching", False)
        return BulkSelection(
            action=data["action"],
            ids=tuple(dict.fromkeys(data.get("ids", ()))),
            select_all_matching=select_all,
            # State stays unset: select_all_matching forces PENDING itself.
            filters=InboxFilters(
                search=filters.get("search", ""),
                date_from=filters.get("date_from"),
                date_to=filters.get("date_to"),
                possible_duplicate=filters.get("possible_duplicate", False),
                keyword=filters.get("keyword", "").strip(),
            ),
            excluded_ids=tuple(data.get("excluded_ids", ())) if select_all else (),
        )


class BulkExecuteSerializer(BulkSelectionSerializer):
    # approve
    owner_id = serializers.UUIDField(required=False, allow_null=True)
    use_default_assignment = serializers.BooleanField(required=False, default=False)
    lead_status = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    lead_source = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    # reject
    reason = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    note = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    confirm_count = serializers.IntegerField(min_value=0)

    def to_settings(self) -> BulkSettings:
        data = self.validated_data
        return BulkSettings(
            owner_id=data.get("owner_id"),
            use_default_assignment=data.get("use_default_assignment", False),
            lead_status=data.get("lead_status") or None,
            lead_source=data.get("lead_source") or None,
            reason=data.get("reason"),
            note=data.get("note"),
            confirm_count=data["confirm_count"],
        )
