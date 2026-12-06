import dataclasses

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from src.modules.shared.presentation.permissions import IsCompanyUser
from src.modules.shared.presentation.tenant import get_tenant_context
from src.modules.whatsapp.presentation.permissions.is_whatsapp_enabled import (
    IsWhatsappEnabled,
)
from src.modules.whatsapp.presentation.permissions.is_whatsapp_manager import (
    IsWhatsappManager,
)

from ..dependencies.whatsapp_dependencies import (
    get_approve_chat_use_case,
    get_inbox_chat_use_case,
    get_inbox_summary_use_case,
    get_keyword_catalog,
    get_keyword_filter_resolver,
    get_list_inbox_use_case,
    get_merge_chat_use_case,
    get_reject_chat_use_case,
    get_restore_chat_use_case,
)
from ..serializers.inbox import (
    ApproveBodySerializer,
    InboxQuerySerializer,
    InboxRowSerializer,
    KeywordOptionSerializer,
    MergeBodySerializer,
    RejectBodySerializer,
)
from ._common import KEYWORD_ERRORS, failure

PERMISSIONS = [IsAuthenticated, IsCompanyUser, IsWhatsappManager, IsWhatsappEnabled]


def _row(ctx, chat_id) -> dict:
    """The chat as an InboxRow, read again after a change."""
    return InboxRowSerializer(get_inbox_chat_use_case(ctx).execute(chat_id)).data


class InboxListView(APIView):
    permission_classes = PERMISSIONS

    def get(self, request):
        query = InboxQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        ctx = get_tenant_context(request)
        inbox_query = query.to_query()
        try:
            # Resolved BEFORE the list runs: a failed lookup is an error, never
            # a partial or an unfiltered list.
            filters = get_keyword_filter_resolver(ctx).apply(inbox_query.filters)
            inbox_query = dataclasses.replace(inbox_query, filters=filters)
        except KEYWORD_ERRORS as error:
            return failure(error)
        result = get_list_inbox_use_case(ctx).execute(inbox_query)
        return Response(
            {
                "results": InboxRowSerializer(result["results"], many=True).data,
                "pagination": result["pagination"],
                "counts": result["counts"],
            },
            status=status.HTTP_200_OK,
        )


class InboxKeywordsView(APIView):
    """The keyword chips of the inbox filter, from the faigen service.

    The faigen key is global (FAIGEN_API_KEY). With FAIGEN_COMPANY_ID set only
    that company gets options; every other company gets an empty list and the
    service is not called. With it empty any company may use the key, which is
    only safe while the LMS has a single company.
    """

    permission_classes = PERMISSIONS

    def get(self, request):
        ctx = get_tenant_context(request)
        try:
            options = get_keyword_catalog().list_keywords(ctx.company_id)
        except KEYWORD_ERRORS as error:
            return failure(error)
        return Response(
            {"results": KeywordOptionSerializer(options, many=True).data},
            status=status.HTTP_200_OK,
        )


class InboxSummaryView(APIView):
    permission_classes = PERMISSIONS

    def get(self, request):
        counts = get_inbox_summary_use_case(get_tenant_context(request)).execute()
        return Response(counts, status=status.HTTP_200_OK)


class InboxDetailView(APIView):
    permission_classes = PERMISSIONS

    def get(self, request, chat_id):
        try:
            return Response(_row(get_tenant_context(request), chat_id))
        except ValueError as error:
            return failure(error)


class InboxApproveView(APIView):
    permission_classes = PERMISSIONS

    def post(self, request, chat_id):
        body = ApproveBodySerializer(data=request.data)
        body.is_valid(raise_exception=True)
        ctx = get_tenant_context(request)
        try:
            result = get_approve_chat_use_case(ctx).execute(
                chat_id, ctx, body.to_settings()
            )
            chat = _row(ctx, chat_id)
        except ValueError as error:  # includes ChatConflict (409 + code)
            return failure(error)
        return Response(
            {"chat": chat, "lead": {"id": result.lead.id, "name": result.lead.name}},
            status=status.HTTP_200_OK,
        )


class InboxRejectView(APIView):
    permission_classes = PERMISSIONS

    def post(self, request, chat_id):
        body = RejectBodySerializer(data=request.data)
        body.is_valid(raise_exception=True)
        ctx = get_tenant_context(request)
        try:
            get_reject_chat_use_case(ctx).execute(
                chat_id,
                ctx,
                body.validated_data["reason"],
                body.validated_data.get("note"),
            )
            chat = _row(ctx, chat_id)
        except ValueError as error:
            return failure(error)
        return Response({"chat": chat}, status=status.HTTP_200_OK)


class InboxMergeView(APIView):
    permission_classes = PERMISSIONS

    def post(self, request, chat_id):
        body = MergeBodySerializer(data=request.data)
        body.is_valid(raise_exception=True)
        ctx = get_tenant_context(request)
        try:
            get_merge_chat_use_case(ctx).execute(
                chat_id, body.validated_data["lead_id"], ctx
            )
            chat = _row(ctx, chat_id)
        except ValueError as error:
            return failure(error)
        return Response({"chat": chat}, status=status.HTTP_200_OK)


class InboxRestoreView(APIView):
    permission_classes = PERMISSIONS

    def post(self, request, chat_id):
        ctx = get_tenant_context(request)
        try:
            get_restore_chat_use_case(ctx).execute(chat_id, ctx)
            chat = _row(ctx, chat_id)
        except ValueError as error:
            return failure(error)
        return Response({"chat": chat}, status=status.HTTP_200_OK)
