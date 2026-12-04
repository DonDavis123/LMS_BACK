from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from src.modules.leads.application.use_cases.lead_alert_settings import (
    _UNSET,
    GetLeadAlertSettingsUseCase,
    UpdateLeadAlertSettingsUseCase,
)
from src.modules.leads.infrastructure.persistence.django_lead_alert_settings_repository import (
    DjangoLeadAlertSettingsRepository,
)
from src.modules.leads.infrastructure.persistence.django_lead_attention_repository import (
    DjangoLeadAttentionRepository,
)
from src.modules.shared.infrastructure.transactions.django_transaction_manager import (
    DjangoTransactionManager,
)
from src.modules.shared.presentation.permissions import IsCompanyUser
from src.modules.shared.presentation.tenant import get_tenant_context
from src.modules.users.domain.entities.role import UserRole

_ADMIN_ROLES = {UserRole.SUPERADMIN.value, UserRole.ADMIN.value}


def _body(settings) -> dict:
    return {"no_action_hours": settings.no_action_hours, "stale_days": settings.stale_days}


class LeadAlertSettingsView(APIView):
    """Per-company timers of the lead no-action alerts."""

    permission_classes = [IsAuthenticated, IsCompanyUser]

    def get(self, request):
        ctx = get_tenant_context(request)
        settings = GetLeadAlertSettingsUseCase(
            DjangoLeadAlertSettingsRepository(company_id=ctx.company_id)
        ).execute()
        return Response(_body(settings), status=status.HTTP_200_OK)

    def patch(self, request):
        ctx = get_tenant_context(request)
        if getattr(request.user, "role", None) not in _ADMIN_ROLES:
            raise PermissionDenied("Only admins can change lead alert settings.")

        data = request.data if hasattr(request.data, "get") else {}
        try:
            settings = UpdateLeadAlertSettingsUseCase(
                DjangoLeadAlertSettingsRepository(company_id=ctx.company_id),
                DjangoLeadAttentionRepository(company_id=ctx.company_id),
                DjangoTransactionManager(),
            ).execute(
                no_action_hours=data.get("no_action_hours", _UNSET),
                stale_days=data.get("stale_days", _UNSET),
            )
        except ValueError as error:
            return Response({"detail": str(error)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(_body(settings), status=status.HTTP_200_OK)
