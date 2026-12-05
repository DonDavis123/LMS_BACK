from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from src.modules.shared.presentation.permissions import IsCompanyUser
from src.modules.shared.presentation.tenant import get_tenant_context
from src.modules.tasks.application.dto.reopen_task import ReopenTaskDTO
from src.modules.tasks.domain.enums.task_status import TaskStatus
from src.modules.tasks.presentation.api.dependencies.task_dependencies import (
    get_reopen_task_use_case,
)
from src.modules.users.domain.entities.role import is_admin_role

from ..serializers.reopen_task import ReopenTaskSerializer
from ..serializers.task import TaskSerializer


class TaskReopenView(APIView):
    permission_classes = [IsAuthenticated, IsCompanyUser]

    def post(self, request, task_id):
        ctx = get_tenant_context(request)

        if not is_admin_role(ctx.role):
            raise PermissionDenied("Only an admin can reopen a verified task.")

        serializer = ReopenTaskSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        dto = ReopenTaskDTO(
            task_id=task_id,
            status=TaskStatus(serializer.validated_data["status"]),
        )

        try:
            task = get_reopen_task_use_case(ctx).execute(
                dto,
                current_user_id=request.user.id,
            )
        except ValueError as error:
            return Response(
                {"detail": str(error)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            TaskSerializer(task).data,
            status=status.HTTP_200_OK,
        )
