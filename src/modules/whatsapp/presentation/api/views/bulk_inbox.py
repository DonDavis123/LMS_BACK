from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from src.modules.shared.presentation.tenant import get_tenant_context

from ..dependencies.whatsapp_dependencies import (
    get_bulk_execute_use_case,
    get_bulk_preview_use_case,
    get_undo_bulk_use_case,
)
from ..serializers.bulk_inbox import BulkExecuteSerializer, BulkSelectionSerializer
from ._common import failure
from .inbox import PERMISSIONS


class InboxBulkPreviewView(APIView):
    permission_classes = PERMISSIONS

    def post(self, request):
        body = BulkSelectionSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        result = get_bulk_preview_use_case(get_tenant_context(request)).execute(
            body.to_selection()
        )
        return Response(result, status=status.HTTP_200_OK)


class InboxBulkExecuteView(APIView):
    permission_classes = PERMISSIONS

    def post(self, request):
        body = BulkExecuteSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        ctx = get_tenant_context(request)
        try:
            result = get_bulk_execute_use_case(ctx).execute(
                body.to_selection(), body.to_settings(), ctx
            )
        except ValueError as error:  # COUNT_CHANGED is a 409 with its code
            return failure(error)
        return Response(result, status=status.HTTP_200_OK)


class InboxBulkUndoView(APIView):
    permission_classes = PERMISSIONS

    def post(self, request, batch_id):
        ctx = get_tenant_context(request)
        try:
            result = get_undo_bulk_use_case(ctx).execute(batch_id, ctx)
        except ValueError as error:  # unknown batch 404, already undone 409
            return failure(error)
        return Response(result, status=status.HTTP_200_OK)
