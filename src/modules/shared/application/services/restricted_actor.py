from uuid import UUID

from src.modules.users.application.interfaces.user_repository import UserRepository
from src.modules.users.domain.entities.role import is_restricted_role


def is_restricted_actor(user_repository: UserRepository, user_id: UUID | None) -> bool:
    """True when the acting user has a restricted role (Relationship Manager).

    Use cases use this for the few rules that differ for such users, for
    example "may not reassign". Which rows a restricted user can *see* is
    handled by the repositories, not here.
    """
    if user_id is None:
        return False
    user = user_repository.get_by_id(user_id)
    return user is not None and is_restricted_role(user.role)
