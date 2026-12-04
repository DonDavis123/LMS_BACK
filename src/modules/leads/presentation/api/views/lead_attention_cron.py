import hmac
import logging

from django.conf import settings
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from src.modules.companies.infrastructure.persistence.active_companies import (
    get_active_company_ids,
)
from src.modules.leads.application.use_cases.reconcile_lead_attention import (
    ReconcileLeadAttentionUseCase,
)
from src.modules.leads.infrastructure.persistence.django_lead_attention_repository import (
    DjangoLeadAttentionRepository,
)
from src.modules.notifications.presentation.api.views.notification_cron import (
    CRON_SECRET_HEADER,
)

logger = logging.getLogger(__name__)


class LeadAttentionCronReconcileView(APIView):
    """Internal daily safety net: recompute every lead's no-action deadline."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        configured_secret = getattr(settings, "NOTIFICATION_CRON_SECRET", None)
        provided_secret = request.headers.get(CRON_SECRET_HEADER)

        if (
            not configured_secret
            or not provided_secret
            or not hmac.compare_digest(provided_secret, configured_secret)
        ):
            return Response(
                {"detail": "Invalid cron credentials."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        recomputed = 0
        failed = 0
        for company_id in get_active_company_ids():
            try:
                recomputed += ReconcileLeadAttentionUseCase(
                    DjangoLeadAttentionRepository(company_id=company_id)
                ).execute(silence_existing=False)
            except Exception:
                logger.exception("Lead attention reconcile failed for company_id=%s", company_id)
                failed += 1

        if failed:
            return Response(
                {"detail": "Lead attention reconcile failed.", "failed_companies": failed},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        return Response(
            {"status": "reconciled", "leads_recomputed": recomputed},
            status=status.HTTP_200_OK,
        )
