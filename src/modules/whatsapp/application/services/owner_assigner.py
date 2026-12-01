from uuid import UUID

from src.modules.users.application.interfaces.user_repository import UserRepository
from src.modules.whatsapp.domain.entities.whatsapp_connection import (
    AssignmentMode,
    WhatsappConnection,
)

NOT_ELIGIBLE = "Selected owner must be an active ADMIN or SUPERADMIN of this company."
NO_OWNER = "No owner is available. Set an owner in the WhatsApp settings."


class OwnerAssigner:
    """Who owns the next lead created from a WhatsApp chat.

    Mirrors LeadForm.pick_owner: ``assign`` only decides (it never writes);
    the caller moves the rotation pointer once the lead really exists.
    """

    def __init__(self, user_repository: UserRepository):
        self.user_repository = user_repository

    def assign(
        self, connection: WhatsappConnection, owner_id: UUID | None = None
    ) -> tuple[UUID, int | None]:
        """Returns (owner_id, rotation_position or None)."""
        eligible = {user.id for user in self.user_repository.get_lead_owners()}

        if owner_id is not None:
            if owner_id not in eligible:
                raise ValueError(NOT_ELIGIBLE)
            return owner_id, None

        if connection.assignment_mode is AssignmentMode.SINGLE_OWNER:
            owner = connection.single_owner
            if owner is None or owner.id not in eligible:
                raise ValueError(NO_OWNER)
            return owner.id, None

        # ROTATION: the first eligible owner after the last one used, wrapping
        # around to the first. Owners that are not eligible any more are skipped.
        candidates = sorted(
            (o for o in connection.rotation_owners if o.id in eligible),
            key=lambda o: o.position,
        )
        if not candidates:
            raise ValueError(NO_OWNER)
        last = connection.last_assigned_position
        if last is not None:
            for owner in candidates:
                if owner.position > last:
                    return owner.id, owner.position
        return candidates[0].id, candidates[0].position
