from rest_framework.permissions import BasePermission

from src.modules.authentication.application.authorization.lead_permissions import (
    LeadPermissions,
)


class CanViewLeads(BasePermission):
    """ADMIN, SUPERADMIN and Relationship Manager (own leads only)."""

    message = "You do not have permission to view leads."

    def has_permission(self, request, view):
        return LeadPermissions.can_view_leads(request.user)
