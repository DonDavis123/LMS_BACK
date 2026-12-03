from rest_framework.permissions import BasePermission

from src.modules.users.domain.entities.role import UserRole

WHATSAPP_MANAGER_ROLES = (UserRole.SUPERADMIN.value, UserRole.ADMIN.value)


class IsWhatsappManager(BasePermission):
    """Company ADMIN and SUPERADMIN only (same roles as lead import)."""

    message = "Only company admins and superadmins can manage the WhatsApp connection."

    def has_permission(self, request, view):
        user = request.user

        return bool(
            user
            and user.is_authenticated
            and user.is_active
            and user.role in WHATSAPP_MANAGER_ROLES
            and getattr(user, "company_id", None) is not None
        )
