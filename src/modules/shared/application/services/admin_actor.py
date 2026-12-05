from uuid import UUID

from src.modules.users.application.interfaces.user_repository import UserRepository
from src.modules.users.domain.entities.role import is_admin_role


def is_admin_actor(user_repository: UserRepository, user_id: UUID | None) -> bool:
    """True when the acting user is an ADMIN or SUPERADMIN.

    Use cases use this for rules that only admins may pass, for example
    verifying a completed task or deleting a verified one.
    """
    if user_id is None:
        return False
    user = user_repository.get_by_id(user_id)
    return user is not None and is_admin_role(user.role)
