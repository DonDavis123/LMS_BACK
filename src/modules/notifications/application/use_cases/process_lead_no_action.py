import logging
from collections import defaultdict
from datetime import datetime

from django.db import DatabaseError

from src.modules.leads.application.dto.lead_attention import DueLead
from src.modules.leads.application.interfaces.lead_attention_repository import (
    LeadAttentionRepository,
)
from src.modules.notifications.application.dto.create_notification import (
    CreateNotificationDTO,
)
from src.modules.notifications.application.use_cases.create_notification import (
    CreateNotificationUseCase,
)
from src.modules.notifications.domain.enums.notification_type import NotificationType
from src.modules.shared.application.interfaces.transaction_manager import (
    TransactionManager,
)
from src.modules.users.application.interfaces.user_repository import UserRepository

logger = logging.getLogger(__name__)

# More due leads than this for one owner collapse into a single digest.
LEAD_NO_ACTION_DIGEST_THRESHOLD = 5


class ProcessLeadNoActionUseCase:
    """Notifies lead owners about leads with no planned or recent follow-up."""

    def __init__(
        self,
        lead_attention_repository: LeadAttentionRepository,
        create_notification_use_case: CreateNotificationUseCase,
        user_repository: UserRepository,
        transaction_manager: TransactionManager,
    ):
        self.lead_attention_repository = lead_attention_repository
        self.create_notification = create_notification_use_case
        self.user_repository = user_repository
        self.transaction_manager = transaction_manager

    def execute(self, as_of: datetime) -> tuple[int, int]:
        due = self.lead_attention_repository.get_due(as_of)
        if not due:
            return 0, 0

        # Re-validate so a missed recalculation never produces a false alert.
        self.lead_attention_repository.recompute({d.lead_id for d in due})
        due = self.lead_attention_repository.get_due(as_of)

        by_owner: dict = defaultdict(list)
        for item in due:
            by_owner[item.owner_id].append(item)

        created = 0
        failures = 0
        for owner_id, items in by_owner.items():
            try:
                created += self.transaction_manager.execute(
                    lambda o=owner_id, i=items: self._process_owner(o, i, as_of)
                )
            except (ValueError, DatabaseError):
                logger.exception("Lead no-action processing failed for owner_id=%s", owner_id)
                failures += 1
        return created, failures

    def _process_owner(self, owner_id, items: list[DueLead], as_of: datetime) -> int:
        created = 0
        owner = self.user_repository.get_by_id(owner_id)
        if owner is not None and owner.is_active:
            if len(items) <= LEAD_NO_ACTION_DIGEST_THRESHOLD:
                for item in items:
                    self.create_notification.execute(
                        CreateNotificationDTO(
                            notification_type=NotificationType.LEAD_NO_ACTION,
                            title="Lead needs action",
                            message=(
                                f"{item.name} has no planned or recent follow-up. "
                                "Add a task or log a call."
                            ),
                            user_id=owner_id,
                            scheduled_for=item.due_at,
                            lead_id=item.lead_id,
                        )
                    )
                    created += 1
            else:
                self.create_notification.execute(
                    CreateNotificationDTO(
                        notification_type=NotificationType.LEAD_NO_ACTION_DIGEST,
                        title="Leads need action",
                        message=(
                            f"{len(items)} leads need follow-up. "
                            "Open Leads and filter by Needs action."
                        ),
                        user_id=owner_id,
                        scheduled_for=as_of,
                        lead_id=None,
                    )
                )
                created += 1
        self.lead_attention_repository.mark_notified(
            [(item.lead_id, item.due_at) for item in items]
        )
        return created
