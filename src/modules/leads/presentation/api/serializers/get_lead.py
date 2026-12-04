from rest_framework import serializers


class OwnerSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()


class LeadSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    company_name = serializers.CharField(allow_null=True, allow_blank=True)
    email = serializers.EmailField(allow_null=True)
    phone = serializers.CharField(allow_null=True, allow_blank=True)
    mobile_number = serializers.CharField()
    lead_source = serializers.CharField()
    owner = OwnerSerializer()
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()
    lead_status = serializers.CharField()
    name_pending = serializers.BooleanField(read_only=True)
    next_action_due_at = serializers.DateTimeField(allow_null=True)