from uuid import UUID

from src.modules.lead_capture.domain.entities.lead_form import MAX_ROTATION_OWNERS
from src.modules.picklists.application.interfaces.picklist_repository import (
    PicklistRepository,
)
from src.modules.picklists.application.services.option_validation import (
    resolve_option_value,
)
from src.modules.picklists.domain.entities.picklist_catalog import SYSTEM_VALUE
from src.modules.shared.application.interfaces.transaction_manager import (
    TransactionManager,
)
from src.modules.users.application.interfaces.user_repository import UserRepository
from src.modules.whatsapp.application.dto.connection_dto import ConnectionDTO
from src.modules.whatsapp.application.interfaces.connection_repository import (
    WhatsappConnectionRepository,
)
from src.modules.whatsapp.application.use_cases._common import (
    NOT_ENABLED,
    NOT_SET_UP,
    ensure_lead_source_option,
    normalize_lead_source,
    normalize_name_prefix,
    to_dto,
)
from src.modules.whatsapp.domain.entities.whatsapp_connection import (
    AssignmentMode,
    ConnectionOwner,
    WhatsappConnection,
)

OWNER_NOT_ELIGIBLE = "Selected owner must be an active ADMIN or SUPERADMIN of this company."


class GetCompanyConnectionUseCase:
    def __init__(self, connection_repository: WhatsappConnectionRepository, company_id: UUID):
        self.connection_repository = connection_repository
        self.company_id = company_id

    def execute(self) -> ConnectionDTO:
        connection = self.connection_repository.get() or WhatsappConnection(
            company_id=self.company_id
        )
        return to_dto(connection)


class UpdateCompanyConnectionUseCase:
    """What a company SUPERADMIN may change. Never the URL, key, number or the
    operator's enable switch."""

    def __init__(
        self,
        connection_repository: WhatsappConnectionRepository,
        user_repository: UserRepository,
        picklist_repository: PicklistRepository,
        transaction_manager: TransactionManager,
    ):
        self.connection_repository = connection_repository
        self.user_repository = user_repository
        self.picklist_repository = picklist_repository
        self.transaction_manager = transaction_manager

    def execute(self, changes: dict) -> ConnectionDTO:
        def run() -> ConnectionDTO:
            connection = self.connection_repository.get_for_update()
            if connection is None:
                raise ValueError(NOT_SET_UP)

            # Same user list the leads module offers as lead owners.
            owners = {u.id: u for u in self.user_repository.get_lead_owners()}
            source_before = connection.lead_source

            self._apply(connection, changes, owners)

            saved = self.connection_repository.save(connection)
            if saved.is_enabled and saved.lead_source != source_before:
                ensure_lead_source_option(self.picklist_repository, saved.lead_source)
            return to_dto(saved)

        return self.transaction_manager.execute(run)

    # ------------------------------------------------------------------

    def _apply(self, connection: WhatsappConnection, changes: dict, owners: dict) -> None:
        if "is_paused" in changes:
            if not isinstance(changes["is_paused"], bool):
                raise ValueError("is_paused must be true or false.")
            if not connection.is_enabled:
                raise ValueError(NOT_ENABLED)
            connection.is_paused = changes["is_paused"]

        if "lead_source" in changes:
            connection.lead_source = normalize_lead_source(changes["lead_source"])

        if "name_prefix" in changes:
            connection.name_prefix = normalize_name_prefix(changes["name_prefix"])

        if "default_status" in changes:
            connection.default_status = self._default_status(
                changes["default_status"], connection.default_status
            )

        owner_fields_sent = False

        if "assignment_mode" in changes:
            owner_fields_sent = True
            try:
                connection.assignment_mode = AssignmentMode(changes["assignment_mode"])
            except ValueError:
                raise ValueError("assignment_mode must be SINGLE_OWNER or ROTATION.") from None

        if "single_owner_id" in changes:
            owner_fields_sent = True
            connection.single_owner = self._single_owner(changes["single_owner_id"], owners)

        if "rotation_owner_ids" in changes:
            owner_fields_sent = True
            rotation = self._rotation_owners(changes["rotation_owner_ids"], owners)
            if [o.id for o in rotation] != [o.id for o in connection.rotation_owners]:
                # The order changed, so the "who is next" pointer is stale.
                connection.last_assigned_position = None
            connection.rotation_owners = rotation

        if owner_fields_sent and not connection.has_eligible_owner:
            if connection.assignment_mode is AssignmentMode.SINGLE_OWNER:
                raise ValueError(
                    "single_owner_id is required when assignment_mode is SINGLE_OWNER."
                )
            raise ValueError(
                "rotation_owner_ids needs at least one owner when "
                "assignment_mode is ROTATION."
            )

    def _default_status(self, raw, current: str) -> str:
        """One of the company's active Lead Status options; blank = none."""
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            return ""
        if not isinstance(raw, str):
            raise ValueError("default_status must be text.")
        resolved = resolve_option_value(
            self.picklist_repository,
            "leads",
            "lead_status",
            raw,
            current_value=current or None,
        )
        return "" if resolved == SYSTEM_VALUE else resolved

    @staticmethod
    def _single_owner(owner_id: UUID | None, owners: dict) -> ConnectionOwner | None:
        if owner_id is None:
            return None
        user = owners.get(owner_id)
        if user is None:
            # Unknown, other company, inactive, deleted or wrong role all
            # look the same, so nothing leaks about other companies.
            raise ValueError(OWNER_NOT_ELIGIBLE)
        return ConnectionOwner(id=user.id, name=user.name)

    @staticmethod
    def _rotation_owners(owner_ids: list[UUID], owners: dict) -> list[ConnectionOwner]:
        if not owner_ids:
            raise ValueError("rotation_owner_ids needs at least one owner.")
        if len(owner_ids) > MAX_ROTATION_OWNERS:
            raise ValueError(
                f"A rotation cannot have more than {MAX_ROTATION_OWNERS} owners."
            )
        if len(set(owner_ids)) != len(owner_ids):
            raise ValueError("rotation_owner_ids cannot contain the same user twice.")

        result = []
        for position, owner_id in enumerate(owner_ids):
            user = owners.get(owner_id)
            if user is None:
                raise ValueError(OWNER_NOT_ELIGIBLE)
            result.append(ConnectionOwner(id=user.id, name=user.name, position=position))
        return result


class ListSyncLogsUseCase:
    LIMIT = 50

    def __init__(self, connection_repository: WhatsappConnectionRepository):
        self.connection_repository = connection_repository

    def execute(self) -> list[dict]:
        return self.connection_repository.list_sync_logs(self.LIMIT)
