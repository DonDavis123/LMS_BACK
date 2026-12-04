from rest_framework.permissions import BasePermission

from src.modules.authentication.application.authorization.lead_permissions import (
    LeadPermissions,
)


class CanViewDashboard(BasePermission):
    """Same rule as the leads list: admins see company-wide numbers, a
    Relationship Manager sees the dashboard narrowed to their own records
    (the repository is built with ``visible_to_user_id``)."""

    message = "You do not have permission to view leads."

    def has_permission(self, request, view):
        return LeadPermissions.can_view_leads(request.user)
