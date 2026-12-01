from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from src.modules.shared.presentation.permissions import IsCompanyUser
from src.modules.shared.presentation.tenant import get_tenant_context
from src.modules.whatsapp.application.interfaces.key_cipher import (
    EncryptionNotConfiguredError,
    KeyCannotBeDecryptedError,
)
from src.modules.whatsapp.application.use_cases.sync import MODE_AUTO
from src.modules.whatsapp.presentation.permissions.is_whatsapp_manager import (
    IsWhatsappManager,
)

from ..dependencies.whatsapp_dependencies import (
    get_confirm_first_import_use_case,
    get_first_import_preview_use_case,
    get_sync_connection_use_case,
)
from ..serializers.connection import FirstImportPreviewSerializer, SyncLogSerializer
from ..throttles import WhatsappSyncNowThrottle
from ._common import failure

PERMISSIONS = [IsAuthenticated, IsCompanyUser, IsWhatsappManager]
# ConflictError is a ValueError, so failure() can answer it with 409.
_ERRORS = (ValueError, EncryptionNotConfiguredError, KeyCannotBeDecryptedError)


class WhatsappSyncNowView(APIView):
    """Sync the caller's own company now. Until the first import is
    confirmed this is a dry run and the log status is PREVIEW."""

    permission_classes = PERMISSIONS
    throttle_classes = [WhatsappSyncNowThrottle]

    def post(self, request):
        ctx = get_tenant_context(request)
        try:
            log = get_sync_connection_use_case(ctx.company_id).execute(MODE_AUTO)
        except _ERRORS as error:
            return failure(error)
        return Response(SyncLogSerializer(log).data, status=status.HTTP_200_OK)


class WhatsappFirstImportPreviewView(APIView):
    permission_classes = PERMISSIONS

    def get(self, request):
        try:
            preview = get_first_import_preview_use_case(
                get_tenant_context(request)
            ).execute()
        except _ERRORS as error:
            return failure(error)
        return Response(
            FirstImportPreviewSerializer(preview).data, status=status.HTTP_200_OK
        )


class WhatsappFirstImportConfirmView(APIView):
    permission_classes = PERMISSIONS

    def post(self, request):
        try:
            log = get_confirm_first_import_use_case(
                get_tenant_context(request)
            ).execute()
        except _ERRORS as error:
            return failure(error)
        return Response(SyncLogSerializer(log).data, status=status.HTTP_200_OK)
