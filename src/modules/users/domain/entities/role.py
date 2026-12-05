from enum import Enum


class UserRole(str, Enum):
    SUPERADMIN = "SUPERADMIN"
    ADMIN = "ADMIN"
    SALES_MANAGER = "SALES_MANAGER"
    SALES_EXECUTIVE = "SALES_EXECUTIVE"
    RELATIONSHIP_MANAGER = "RELATIONSHIP_MANAGER"
    PLATFORM_SUPERADMIN = "PLATFORM_SUPERADMIN"


# Roles that can currently be assigned through user management.
MANAGEABLE_ROLES = (
    UserRole.SUPERADMIN,
    UserRole.ADMIN,
    UserRole.RELATIONSHIP_MANAGER,
)

# Roles that can own leads, contacts, tasks, calls and meetings (be the
# "owner" / "host" of a record).
OWNER_ROLES = (
    UserRole.SUPERADMIN,
    UserRole.ADMIN,
    UserRole.RELATIONSHIP_MANAGER,
)

# Roles that only see their own slice of the data: the leads and contacts
# they own, the tasks, meetings and calls that belong to them or to those
# leads / contacts, and the deals they own or that are linked to those leads,
# contacts or to their accounts (read-only). They can also view every company
# (read-only) and convert their own leads. Everything else in the CRM
# (exports, imports, administration, the team calendar) is closed to them.
RESTRICTED_ROLES = (
    UserRole.RELATIONSHIP_MANAGER,
)

# Roles that can verify (close) completed tasks and reopen verified ones.
# SALES_MANAGER is deliberately not included.
ADMIN_ROLES = (
    UserRole.SUPERADMIN,
    UserRole.ADMIN,
)


def _role_value(role) -> str | None:
    if role is None:
        return None
    return str(getattr(role, "value", role))


def is_owner_role(role) -> bool:
    """True when ``role`` (enum or plain string) may own records."""
    return _role_value(role) in {item.value for item in OWNER_ROLES}


def is_restricted_role(role) -> bool:
    """True when ``role`` (enum or plain string) only sees its own records."""
    return _role_value(role) in {item.value for item in RESTRICTED_ROLES}


def is_admin_role(role) -> bool:
    """True for ADMIN and SUPERADMIN (can verify / reopen verified tasks)."""
    return _role_value(role) in {item.value for item in ADMIN_ROLES}
