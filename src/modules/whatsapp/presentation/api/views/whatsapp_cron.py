import hmac
import logging

from django.conf import settings
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from ..dependencies.whatsapp_dependencies import get_sync_all_connections_use_case

logger = logging.getLogger(__name__)

CRON_SECRET_HEADER = "X-Cron-Secret"


class WhatsappCronSyncView(APIView):
    """
    Internal machine-to-machine trigger that syncs every company's WhatsApp
    chats. Same authentication as the notification cron: a shared secret in
    the X-Cron-Secret header, separate from the normal JWT flow.
    """

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        configured_secret = getattr(settings, "WHATSAPP_CRON_SECRET", None)
        provided_secret = request.headers.get(CRON_SECRET_HEADER)

        if not configured_secret or not provided_secret:
            return Response(
                {"detail": "Invalid cron credentials."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        if not hmac.compare_digest(provided_secret, configured_secret):
            return Response(
                {"detail": "Invalid cron credentials."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        try:
            result = get_sync_all_connections_use_case().execute()
        except Exception:
            logger.exception("WhatsApp cron sync failed")
            return Response(
                {"detail": "WhatsApp sync failed."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        if result.failed_company_ids:
            # Other companies were still synced, but the scheduler must see
            # that something failed instead of a silent 200.
            return Response(
                {
                    "detail": "WhatsApp sync failed.",
                    "failed_companies": len(result.failed_company_ids),
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        logger.info("WhatsApp cron sync completed")

        return Response(
            {
                "status": "processed",
                "companies_synced": result.companies_synced,
                "chats_created": result.chats_created,
                "chats_updated": result.chats_updated,
                "failures": result.failures,
            },
            status=status.HTTP_200_OK,
        )
