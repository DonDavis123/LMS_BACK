from rest_framework import serializers

from src.modules.tasks.domain.enums.task_status import TaskStatus


class ReopenTaskSerializer(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=[
            (status.value, status.value)
            for status in TaskStatus
            if status != TaskStatus.COMPLETED
        ],
        required=False,
        default=TaskStatus.IN_PROGRESS.value,
    )
