"""Tells a company's superadmins that a WhatsApp sync found new leads.

The WhatsApp inbox is for company superadmins only, so they are the ones told.
The notification goes through the normal notifications module, so it shows in
the bell with the unread badge, and the browser plays the notification sound
the next time it polls (see NotificationBell in the frontend).
"""

import logging
from datetime import datetime, timezone
from uuid import UUID

from src.modules.meetings.infrastructure.persistence.django_meeting_repository import (
    DjangoMeetingRepository,
)
from src.modules.notifications.application.dto.create_notification import (
    CreateNotificationDTO,
)
from src.modules.notifications.application.use_cases.create_notification import (
    CreateNotificationUseCase,
)
from src.modules.notifications.domain.enums.notification_type import NotificationType
from src.modules.notifications.infrastructure.persistence.django_notification_repository import (
    DjangoNotificationRepository,
)
from src.modules.reminders.infrastructure.persistence.django_reminder_repository import (
    DjangoReminderRepository,
)
from src.modules.shared.infrastructure.transactions.django_transaction_manager import (
    DjangoTransactionManager,
)
from src.modules.tasks.infrastructure.persistence.django_task_repository import (
    DjangoTaskRepository,
)
from src.modules.users.domain.entities.role import UserRole
from src.modules.users.infrastructure.persistence.user_repository import (
    DjangoUserRepository,
)

logger = logging.getLogger(__name__)

TITLE = "New WhatsApp leads"


def build_message(created: int) -> str:
    noun = "lead" if created == 1 else "leads"
    return (
        f"{created} new WhatsApp {noun} found in the latest sync. "
        "Open the WhatsApp inbox to review."
    )


class SuperadminNewLeadsNotifier:
    """Callable for ``SyncConnectionUseCase(new_leads_notifier=...)``."""

    def __init__(self, company_id: UUID):
        self.company_id = company_id

    def __call__(self, created: int) -> None:
        if created <= 0:
            return

        user_repository = DjangoUserRepository(company_id=self.company_id)
        create_notification = CreateNotificationUseCase(
            DjangoNotificationRepository(company_id=self.company_id),
            user_repository,
            DjangoTaskRepository(company_id=self.company_id),
            DjangoMeetingRepository(company_id=self.company_id),
            DjangoReminderRepository(company_id=self.company_id),
            DjangoTransactionManager(),
        )

        # Active ADMIN/SUPERADMINs of this company, narrowed to superadmins.
        recipients = [
            user
            for user in user_repository.get_lead_owners()
            if user.role == UserRole.SUPERADMIN
        ]

        message = build_message(created)
        for user in recipients:
            try:
                create_notification.execute(
                    CreateNotificationDTO(
                        notification_type=NotificationType.WHATSAPP_NEW_LEADS,
                        title=TITLE,
                        message=message,
                        user_id=user.id,
                        scheduled_for=datetime.now(timezone.utc),
                    )
                )
            except Exception:
                # One recipient failing must not stop the others.
                logger.exception(
                    "Could not notify user_id=%s of new WhatsApp leads "
                    "(company_id=%s)",
                    user.id,
                    self.company_id,
                )
