from dataclasses import dataclass
from uuid import UUID

from src.modules.users.domain.entities.role import is_restricted_role


@dataclass(frozen=True)
class TenantContext:
    """Who is acting and for which company.

    Built on the server from the authenticated user (never from request
    data) and handed to the dependency factories, which scope every
    repository to ``company_id``.
    """

    company_id: UUID
    user_id: UUID
    role: str

    @property
    def is_restricted(self) -> bool:
        """True for roles that only see their own records (e.g. RM)."""
        return is_restricted_role(self.role)

    @property
    def visibility_user_id(self) -> UUID | None:
        """The user whose records the repositories are limited to.

        ``None`` means no limit (the whole company). The dependency factories
        pass this to the lead / contact / task / meeting / call repositories.
        """
        return self.user_id if self.is_restricted else None
