from src.modules.users.domain.entities.role import UserRole


class LeadPermissions:

    @staticmethod
    def can_view_all_leads(user) -> bool:
        return (
            user.is_authenticated
            and user.role in {
                UserRole.SUPERADMIN,
                UserRole.ADMIN,
            }
        )

    @staticmethod
    def can_view_leads(user) -> bool:
        """Every role that has a lead list.

        Admins and superadmins see all leads; a Relationship Manager sees the
        list too, but the repository narrows it to the leads they own.
        """
        return (
            LeadPermissions.can_view_all_leads(user)
            or (
                user.is_authenticated
                and user.role == UserRole.RELATIONSHIP_MANAGER
            )
        )
