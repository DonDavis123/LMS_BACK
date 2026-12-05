from rest_framework import serializers


class TaskReadSerializer(serializers.Serializer):
    """Serializer for task read endpoints.

    Relationship IDs are retained for backwards compatibility while display
    names are exposed so clients do not have to render UUIDs as human-readable
    record names.
    """

    id = serializers.UUIDField(source="task.id")
    subject = serializers.CharField(source="task.subject")
    due_date = serializers.DateField(source="task.due_date", allow_null=True)
    priority = serializers.CharField(source="task.priority.value")
    owner_id = serializers.UUIDField(source="task.owner_id")
    owner_name = serializers.CharField(allow_null=True)
    assigned_to_id = serializers.UUIDField(source="task.assigned_to_id", allow_null=True)
    assigned_to_name = serializers.CharField(allow_null=True)
    reminder_at = serializers.DateTimeField(source="task.reminder_at", allow_null=True)

    lead_id = serializers.UUIDField(source="task.lead_id", allow_null=True)
    lead_name = serializers.CharField(allow_null=True)

    contact_id = serializers.UUIDField(source="task.contact_id", allow_null=True)
    contact_name = serializers.CharField(allow_null=True)

    account_id = serializers.UUIDField(source="task.account_id", allow_null=True)
    account_name = serializers.CharField(allow_null=True)

    status = serializers.CharField(source="task.status.value")
    description = serializers.CharField(source="task.description", allow_null=True)
    created_by_id = serializers.UUIDField(source="task.created_by_id")
    created_at = serializers.DateTimeField(source="task.created_at")
    updated_at = serializers.DateTimeField(source="task.updated_at")

    # Completion / verification (read-only).
    completed_at = serializers.DateTimeField(source="task.completed_at", allow_null=True)
    completed_by_id = serializers.UUIDField(source="task.completed_by_id", allow_null=True)
    completed_by_name = serializers.CharField(allow_null=True)
    verified_at = serializers.DateTimeField(source="task.verified_at", allow_null=True)
    verified_by_id = serializers.UUIDField(source="task.verified_by_id", allow_null=True)
    verified_by_name = serializers.CharField(allow_null=True)
    verification_note = serializers.CharField(source="task.verification_note", allow_null=True)
    # "Not Completed" / "Pending" / "Verified", so clients need not derive it.
    verification_status = serializers.CharField(source="task.verification_status")
