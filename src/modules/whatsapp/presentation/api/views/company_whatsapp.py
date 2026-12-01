from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from src.modules.shared.presentation.permissions import IsCompanyUser
from src.modules.shared.presentation.tenant import get_tenant_context
from src.modules.whatsapp.presentation.permissions.is_whatsapp_manager import (
    IsWhatsappManager,
)

from ..dependencies.whatsapp_dependencies import (
    get_company_connection_use_case,
    get_list_sync_logs_use_case,
    get_update_company_connection_use_case,
)
from ..serializers.connection import (
    CompanyConnectionSerializer,
    CompanyUpdateSerializer,
    SyncLogSerializer,
)
from ._common import failure, sent_fields

PERMISSIONS = [IsAuthenticated, IsCompanyUser, IsWhatsappManager]


class WhatsappConnectionView(APIView):
    permission_classes = PERMISSIONS

    def get(self, request):
        dto = get_company_connection_use_case(get_tenant_context(request)).execute()
        return Response(CompanyConnectionSerializer(dto).data, status=status.HTTP_200_OK)

    def put(self, request):
        serializer = CompanyUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        changes = sent_fields(
            serializer,
            (
                "is_paused",
                "lead_source",
                "name_prefix",
                "default_status",
                "assignment_mode",
                "single_owner_id",
                "rotation_owner_ids",
            ),
        )
        try:
            dto = get_update_company_connection_use_case(
                get_tenant_context(request)
            ).execute(changes)
        except ValueError as error:
            return failure(error)
        return Response(CompanyConnectionSerializer(dto).data, status=status.HTTP_200_OK)


class WhatsappSyncLogsView(APIView):
    permission_classes = PERMISSIONS

    def get(self, request):
        logs = get_list_sync_logs_use_case(get_tenant_context(request)).execute()
        return Response(SyncLogSerializer(logs, many=True).data, status=status.HTTP_200_OK)
