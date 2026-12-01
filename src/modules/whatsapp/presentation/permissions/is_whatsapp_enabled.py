from rest_framework.permissions import BasePermission

from src.modules.shared.presentation.tenant import get_tenant_context
from src.modules.whatsapp.application.use_cases._common import NOT_ENABLED
from src.modules.whatsapp.infrastructure.persistence.django_connection_repository import (
    DjangoWhatsappConnectionRepository,
)


class IsWhatsappEnabled(BasePermission):
    """The platform operator switched WhatsApp on for this company.

    Use it AFTER IsWhatsappManager: it needs an authenticated company user.
    """

    message = NOT_ENABLED

    def has_permission(self, request, view):
        ctx = get_tenant_context(request)
        connection = DjangoWhatsappConnectionRepository(company_id=ctx.company_id).get()
        return bool(connection is not None and connection.is_enabled)
