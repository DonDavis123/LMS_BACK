import logging

from django.core.management.base import BaseCommand
from django.utils import timezone

from src.modules.calls.infrastructure.persistence.django_call_repository import DjangoCallRepository
from src.modules.companies.infrastructure.persistence.active_companies import get_active_company_ids
from src.modules.leads.infrastructure.persistence.django_lead_attention_repository import DjangoLeadAttentionRepository
from src.modules.meetings.infrastructure.persistence.django_meeting_repository import DjangoMeetingRepository
from src.modules.meetings.presentation.api.dependencies.meeting_dependencies import (
    get_send_meeting_participant_reminders_use_case,
)
from src.modules.notifications.application.dto.process_notifications import ProcessNotificationsResult
from src.modules.notifications.application.use_cases.process_notifications import ProcessNotificationsUseCase
from src.modules.notifications.infrastructure.persistence.django_notification_repository import DjangoNotificationRepository
from src.modules.reminders.infrastructure.persistence.django_reminder_repository import DjangoReminderRepository
from src.modules.shared.infrastructure.transactions.django_transaction_manager import DjangoTransactionManager
from src.modules.tasks.infrastructure.persistence.django_task_repository import DjangoTaskRepository
from src.modules.timeline.infrastructure.persistence.django_timeline_repository import DjangoTimelineRepository
from src.modules.timeline.infrastructure.timeline_recorder import DefaultTimelineRecorder
from src.modules.users.infrastructure.persistence.user_repository import DjangoUserRepository

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Process due reminders, task/meeting notification events and overdue planned calls once."

    def handle(self, *args, **options):
        now = timezone.now()
        self.stdout.write(f"Processing notifications at {now.isoformat()}")
        try:
            result = ProcessNotificationsResult()
            meeting_reminder_emails_sent = 0
            for company_id in get_active_company_ids():
                try:
                    meeting_reminder_emails_sent += (
                        get_send_meeting_participant_reminders_use_case(company_id).execute(now)
                    )
                except Exception:
                    logger.exception(
                        "Meeting participant reminders failed for company_id=%s", company_id
                    )
                try:
                    company_result = ProcessNotificationsUseCase(
                        notification_repository=DjangoNotificationRepository(company_id=company_id),
                        reminder_repository=DjangoReminderRepository(company_id=company_id),
                        task_repository=DjangoTaskRepository(company_id=company_id),
                        meeting_repository=DjangoMeetingRepository(company_id=company_id),
                        user_repository=DjangoUserRepository(company_id=company_id),
                        transaction_manager=DjangoTransactionManager(),
                        call_repository=DjangoCallRepository(company_id=company_id),
                        timeline_recorder=DefaultTimelineRecorder(
                            DjangoTimelineRepository(company_id=company_id)
                        ),
                        lead_attention_repository=DjangoLeadAttentionRepository(
                            company_id=company_id
                        ),
                    ).execute(now, timezone.localtime(now))
                    result = result + company_result
                except Exception:
                    logger.exception("Notification processing failed for company_id=%s", company_id)
                    result = result + ProcessNotificationsResult(failures=1)
        except Exception:
            logger.exception("Notification processing failed")
            self.stderr.write(self.style.ERROR("Notification processing failed."))
            raise

        self.stdout.write(self.style.SUCCESS("Notification processing completed."))
        self.stdout.write(f"Reminders processed: {result.reminders_processed}")
        self.stdout.write(f"Reminders deleted: {result.reminders_deleted}")
        self.stdout.write(f"Task notifications created: {result.task_notifications_created}")
        self.stdout.write(f"Meeting notifications created: {result.meeting_notifications_created}")
        self.stdout.write(f"Meeting reminder emails sent: {meeting_reminder_emails_sent}")
        self.stdout.write(f"Duplicates skipped: {result.duplicates_skipped}")
        self.stdout.write(f"Planned calls marked missed: {result.calls_marked_missed}")
        self.stdout.write(f"Lead no-action notifications created: {result.lead_notifications_created}")
        self.stdout.write(f"Expired notifications deleted: {result.expired_notifications_deleted}")
        self.stdout.write(f"Failures: {result.failures}")
