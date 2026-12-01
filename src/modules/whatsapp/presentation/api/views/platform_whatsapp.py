from uuid import UUID

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from src.modules.companies.presentation.api.views._common import load_actor
from src.modules.shared.presentation.permissions import IsPlatformSuperAdmin
from src.modules.whatsapp.application.interfaces.key_cipher import (
    EncryptionNotConfiguredError,
    KeyCannotBeDecryptedError,
)

from ..dependencies.whatsapp_dependencies import (
    get_operator_connection_use_case,
    get_rotate_key_use_case,
    get_test_connection_use_case,
    get_update_operator_connection_use_case,
)
from ..serializers.connection import (
    OperatorConnectionSerializer,
    OperatorUpdateSerializer,
    RotateKeySerializer,
    TestResultSerializer,
)
from ..throttles import WhatsappRotateKeyThrottle, WhatsappTestThrottle
from ._common import failure, sent_fields

PERMISSIONS = [IsAuthenticated, IsPlatformSuperAdmin]
_ERRORS = (ValueError, EncryptionNotConfiguredError, KeyCannotBeDecryptedError)


class PlatformWhatsappConnectionView(APIView):
    permission_classes = PERMISSIONS

    def get(self, request, company_id: UUID):
        try:
            dto = get_operator_connection_use_case().execute(load_actor(request), company_id)
        except _ERRORS as error:
            return failure(error)
        return Response(OperatorConnectionSerializer(dto).data, status=status.HTTP_200_OK)

    def put(self, request, company_id: UUID):
        serializer = OperatorUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        changes = sent_fields(
            serializer,
            ("provider_base_url", "api_key", "whatsapp_number", "is_enabled"),
        )
        try:
            dto = get_update_operator_connection_use_case().execute(
                load_actor(request), company_id, changes
            )
        except _ERRORS as error:
            return failure(error)
        return Response(OperatorConnectionSerializer(dto).data, status=status.HTTP_200_OK)


class PlatformWhatsappTestView(APIView):
    permission_classes = PERMISSIONS
    throttle_classes = [WhatsappTestThrottle]

    def post(self, request, company_id: UUID):
        try:
            result = get_test_connection_use_case().execute(load_actor(request), company_id)
        except _ERRORS as error:
            return failure(error)
        return Response(
            TestResultSerializer(
                {
                    "ok": result.ok,
                    "total_chats": result.total_chats,
                    "message": result.message,
                }
            ).data,
            status=status.HTTP_200_OK,
        )


class PlatformWhatsappRotateKeyView(APIView):
    permission_classes = PERMISSIONS
    throttle_classes = [WhatsappRotateKeyThrottle]

    def post(self, request, company_id: UUID):
        serializer = RotateKeySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            dto = get_rotate_key_use_case().execute(
                load_actor(request), company_id, serializer.validated_data["api_key"]
            )
        except _ERRORS as error:
            return failure(error)
        return Response(OperatorConnectionSerializer(dto).data, status=status.HTTP_200_OK)
