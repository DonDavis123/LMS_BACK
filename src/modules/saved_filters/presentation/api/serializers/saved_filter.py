from rest_framework import serializers


class SavedFilterSerializer(serializers.Serializer):
    scope = serializers.CharField()
    filters = serializers.DictField()
    updated_at = serializers.DateTimeField()


class SaveFilterSerializer(serializers.Serializer):
    # Size and JSON rules live in the domain.
    filters = serializers.DictField()
