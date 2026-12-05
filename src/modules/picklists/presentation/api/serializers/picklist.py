from rest_framework import serializers


class PicklistOptionSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    value = serializers.CharField()
    sort_order = serializers.IntegerField()
    is_active = serializers.BooleanField()
    is_system = serializers.BooleanField()
    # Palette key, or "" when no colour has been chosen.
    color = serializers.CharField(allow_blank=True)
    stops_inactivity_alerts = serializers.BooleanField(default=False)
    # Lead Status only: changing a lead to this status needs a next due date.
    requires_due_date = serializers.BooleanField(default=False)
    # Present only in the admin view (include_inactive=true).
    usage_count = serializers.IntegerField(allow_null=True)


class PicklistFieldSerializer(serializers.Serializer):
    module = serializers.CharField()
    field = serializers.CharField()
    label = serializers.CharField()
    options = PicklistOptionSerializer(many=True)


class CreatePicklistOptionSerializer(serializers.Serializer):
    # Length/whitespace rules live in the domain (they differ per field).
    value = serializers.CharField(trim_whitespace=False)
    # Palette key; whether it is a known colour is checked in the domain.
    color = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    # Only used for leads / lead_status; ignored for any other field.
    stops_inactivity_alerts = serializers.BooleanField(required=False)
    # Only used for leads / lead_status; defaults to true there.
    requires_due_date = serializers.BooleanField(required=False)


class UpdatePicklistOptionSerializer(serializers.Serializer):
    value = serializers.CharField(required=False, trim_whitespace=False)
    is_active = serializers.BooleanField(required=False)
    color = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    stops_inactivity_alerts = serializers.BooleanField(required=False)
    requires_due_date = serializers.BooleanField(required=False)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError(
                "Provide a new value, color, is_active, stops_inactivity_alerts "
                "and/or requires_due_date."
            )
        return attrs


class ReorderPicklistOptionsSerializer(serializers.Serializer):
    ordered_ids = serializers.ListField(
        child=serializers.UUIDField(),
        allow_empty=False,
    )
