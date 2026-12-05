from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from src.modules.shared.presentation.permissions import IsCompanyUser
from src.modules.shared.presentation.tenant import get_tenant_context
from src.modules.tasks.application.dto.bulk_verify_tasks import BulkVerifyTasksDTO
from src.modules.tasks.presentation.api.dependencies.task_dependencies import (
    get_bulk_verify_tasks_use_case,
)
from src.modules.users.domain.entities.role import is_admin_role

from ..serializers.bulk_verify_tasks import BulkVerifyTasksSerializer


class TaskBulkVerifyView(APIView):
    permission_classes = [IsAuthenticated, IsCompanyUser]

    def post(self, request):
        ctx = get_tenant_context(request)

        if not is_admin_role(ctx.role):
            raise PermissionDenied("Only an admin can verify tasks.")

        serializer = BulkVerifyTasksSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        dto = BulkVerifyTasksDTO(
            task_ids=list(serializer.validated_data["task_ids"]),
            note=serializer.validated_data.get("note"),
        )

        try:
            result = get_bulk_verify_tasks_use_case(ctx).execute(
                dto,
                current_user_id=request.user.id,
            )
        except ValueError as error:
            return Response(
                {"detail": str(error)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {
                "verified": [str(task_id) for task_id in result["verified"]],
                "skipped": [
                    {"id": str(item["id"]), "reason": item["reason"]}
                    for item in result["skipped"]
                ],
            },
            status=status.HTTP_200_OK,
        )
