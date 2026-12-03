from rest_framework.permissions import SAFE_METHODS, BasePermission

from src.modules.users.domain.entities.role import is_restricted_role


class IsNotRestrictedRole(BasePermission):
    """Closes an endpoint to restricted roles (Relationship Manager).

    Used on the parts of the CRM a Relationship Manager has no access to:
    companies (accounts), deals, exports, mail recipient lookups of
    companies, lead conversion, picklist management and so on. Combine it
    with ``IsAuthenticated`` and ``IsCompanyUser``.
    """

    message = "Your role does not have access to this resource."

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and not is_restricted_role(user.role)
        )


class IsNotRestrictedRoleForWrites(BasePermission):
    """Read-only for restricted roles (Relationship Manager).

    Safe methods (GET, HEAD, OPTIONS) are open to every company user; any
    write is refused for a restricted role. Used on companies (accounts),
    which a Relationship Manager may view but not change.
    """

    message = "Your role can view this resource but not change it."

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated):
            return False
        if request.method in SAFE_METHODS:
            return True
        return not is_restricted_role(user.role)
