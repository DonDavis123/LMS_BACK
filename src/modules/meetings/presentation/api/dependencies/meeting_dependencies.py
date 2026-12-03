from src.modules.shared.application.tenant_context import TenantContext
from src.modules.contacts.infrastructure.persistence.contacts_repository import DjangoContactRepository
from src.modules.leads.infrastructure.persistence.django_lead_repository import DjangoLeadRepository
from src.modules.google_integration.presentation.api.dependencies.google_dependencies import (
    get_google_access_token_service,
)
from src.modules.meetings.application.services.meeting_conference_service import (
    MeetingConferenceService,
)
from src.modules.meetings.application.services.meeting_notification_service import (
    MeetingNotificationService,
)
from src.modules.meetings.application.use_cases.add_meeting_conference import (
    AddMeetingConferenceUseCase,
)
from src.modules.meetings.application.use_cases.create_meeting import CreateMeetingUseCase
from src.modules.meetings.application.use_cases.send_meeting_participant_reminders import (
    SendMeetingParticipantRemindersUseCase,
)
from src.modules.meetings.infrastructure.google_meet_provider import GoogleMeetProvider
from src.modules.meetings.infrastructure.meeting_reminder_emailer import MeetingReminderEmailer
from src.modules.reminders.application.services.reminder_sync_service import ReminderSyncService
from src.modules.reminders.infrastructure.persistence.django_reminder_repository import DjangoReminderRepository
from src.modules.meetings.application.use_cases.delete_meeting import DeleteMeetingUseCase
from src.modules.meetings.application.use_cases.get_meeting import GetMeetingUseCase
from src.modules.meetings.application.use_cases.get_meetings import GetMeetingsUseCase
from src.modules.meetings.application.use_cases.update_meeting import UpdateMeetingUseCase
from src.modules.meetings.infrastructure.persistence.django_meeting_repository import DjangoMeetingRepository
from src.modules.shared.infrastructure.transactions.django_transaction_manager import DjangoTransactionManager
from src.modules.timeline.infrastructure.persistence.django_timeline_repository import DjangoTimelineRepository
from src.modules.timeline.infrastructure.timeline_recorder import DefaultTimelineRecorder
from src.modules.users.infrastructure.persistence.user_repository import DjangoUserRepository


def recorder(ctx: TenantContext):
    return DefaultTimelineRecorder(DjangoTimelineRepository(company_id=ctx.company_id))


def transaction_manager():
    return DjangoTransactionManager()


def reminder_sync_service(ctx: TenantContext):
    return ReminderSyncService(DjangoReminderRepository(company_id=ctx.company_id))


def conference_service(ctx: TenantContext) -> MeetingConferenceService:
    return MeetingConferenceService(
        DjangoMeetingRepository(company_id=ctx.company_id, visible_to_user_id=ctx.visibility_user_id),
        DjangoUserRepository(company_id=ctx.company_id),
        GoogleMeetProvider(get_google_access_token_service(ctx.company_id)),
    )


def notification_service(ctx: TenantContext) -> MeetingNotificationService:
    return _build_notification_service(ctx.company_id)


def _build_notification_service(company_id) -> MeetingNotificationService:
    meeting_repository = DjangoMeetingRepository(company_id=company_id)
    user_repository = DjangoUserRepository(company_id=company_id)
    return MeetingNotificationService(
        meeting_repository,
        user_repository,
        MeetingReminderEmailer(),
        MeetingConferenceService(
            meeting_repository,
            user_repository,
            GoogleMeetProvider(get_google_access_token_service(company_id)),
        ),
    )


def get_create_meeting_use_case(ctx: TenantContext) -> CreateMeetingUseCase:
    return CreateMeetingUseCase(
        DjangoMeetingRepository(company_id=ctx.company_id, visible_to_user_id=ctx.visibility_user_id),
        DjangoUserRepository(company_id=ctx.company_id),
        DjangoLeadRepository(company_id=ctx.company_id, visible_to_user_id=ctx.visibility_user_id),
        DjangoContactRepository(company_id=ctx.company_id, visible_to_user_id=ctx.visibility_user_id),
        recorder(ctx),
        transaction_manager(),
        reminder_sync_service(ctx),
        conference_service(ctx),
        notification_service(ctx),
    )


def get_meetings_use_case(ctx: TenantContext) -> GetMeetingsUseCase:
    return GetMeetingsUseCase(DjangoMeetingRepository(company_id=ctx.company_id, visible_to_user_id=ctx.visibility_user_id))


def get_meeting_use_case(ctx: TenantContext) -> GetMeetingUseCase:
    return GetMeetingUseCase(DjangoMeetingRepository(company_id=ctx.company_id, visible_to_user_id=ctx.visibility_user_id))


def get_update_meeting_use_case(ctx: TenantContext) -> UpdateMeetingUseCase:
    return UpdateMeetingUseCase(
        DjangoMeetingRepository(company_id=ctx.company_id, visible_to_user_id=ctx.visibility_user_id),
        DjangoUserRepository(company_id=ctx.company_id),
        DjangoLeadRepository(company_id=ctx.company_id, visible_to_user_id=ctx.visibility_user_id),
        DjangoContactRepository(company_id=ctx.company_id, visible_to_user_id=ctx.visibility_user_id),
        recorder(ctx),
        transaction_manager(),
        reminder_sync_service(ctx),
        conference_service(ctx),
        notification_service(ctx),
    )


def get_delete_meeting_use_case(ctx: TenantContext) -> DeleteMeetingUseCase:
    return DeleteMeetingUseCase(
        DjangoMeetingRepository(company_id=ctx.company_id, visible_to_user_id=ctx.visibility_user_id),
        recorder(ctx),
        transaction_manager(),
        reminder_sync_service(ctx),
        conference_service(ctx),
        notification_service(ctx),
    )


def get_add_meeting_conference_use_case(ctx: TenantContext) -> AddMeetingConferenceUseCase:
    return AddMeetingConferenceUseCase(
        DjangoMeetingRepository(company_id=ctx.company_id, visible_to_user_id=ctx.visibility_user_id),
        conference_service(ctx),
    )


def get_send_meeting_participant_reminders_use_case(
    company_id,
) -> SendMeetingParticipantRemindersUseCase:
    """Used by the notification cron, which has no request/TenantContext."""
    return SendMeetingParticipantRemindersUseCase(
        DjangoMeetingRepository(company_id=company_id),
        _build_notification_service(company_id),
        MeetingReminderEmailer(),
    )
