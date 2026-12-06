import dataclasses

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from src.modules.shared.presentation.tenant import get_tenant_context

from ..dependencies.whatsapp_dependencies import (
    get_bulk_execute_use_case,
    get_bulk_preview_use_case,
    get_keyword_filter_resolver,
    get_undo_bulk_use_case,
)
from ..serializers.bulk_inbox import BulkExecuteSerializer, BulkSelectionSerializer
from ._common import KEYWORD_ERRORS, failure
from .inbox import PERMISSIONS


def _with_keyword(selection, ctx):
    """The selection with its keyword resolved to conversation ids.

    Only "select all matching" reads the filters, so only then is the provider
    asked. Preview and execute both call this first, so they see the same ids.
    """
    if not selection.select_all_matching:
        return selection
    filters = get_keyword_filter_resolver(ctx).apply(selection.filters)
    return dataclasses.replace(selection, filters=filters)


class InboxBulkPreviewView(APIView):
    permission_classes = PERMISSIONS

    def post(self, request):
        body = BulkSelectionSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        ctx = get_tenant_context(request)
        try:
            selection = _with_keyword(body.to_selection(), ctx)
            result = get_bulk_preview_use_case(ctx).execute(selection)
        except KEYWORD_ERRORS as error:
            return failure(error)
        return Response(result, status=status.HTTP_200_OK)


class InboxBulkExecuteView(APIView):
    permission_classes = PERMISSIONS

    def post(self, request):
        body = BulkExecuteSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        ctx = get_tenant_context(request)
        try:
            selection = _with_keyword(body.to_selection(), ctx)
            result = get_bulk_execute_use_case(ctx).execute(
                selection, body.to_settings(), ctx
            )
        except KEYWORD_ERRORS as error:  # COUNT_CHANGED is a 409 with its code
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
