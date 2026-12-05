from src.modules.shared.application.tenant_context import TenantContext
from src.modules.accounts.infrastructure.persistence.django_account_repository import DjangoAccountRepository
from src.modules.contacts.infrastructure.persistence.contacts_repository import DjangoContactRepository
from src.modules.leads.infrastructure.persistence.django_lead_repository import DjangoLeadRepository
from src.modules.tasks.application.use_cases.bulk_verify_tasks import BulkVerifyTasksUseCase
from src.modules.tasks.application.use_cases.create_task import CreateTaskUseCase
from src.modules.reminders.application.services.reminder_sync_service import ReminderSyncService
from src.modules.reminders.infrastructure.persistence.django_reminder_repository import DjangoReminderRepository
from src.modules.tasks.application.use_cases.delete_task import DeleteTaskUseCase
from src.modules.tasks.application.use_cases.get_task import GetTaskUseCase
from src.modules.tasks.application.use_cases.get_tasks import GetTasksUseCase
from src.modules.tasks.application.use_cases.reopen_task import ReopenTaskUseCase
from src.modules.tasks.application.use_cases.update_task import UpdateTaskUseCase
from src.modules.tasks.application.use_cases.verify_task import VerifyTaskUseCase
from src.modules.tasks.infrastructure.persistence.django_task_repository import DjangoTaskRepository
from src.modules.users.infrastructure.persistence.user_repository import DjangoUserRepository
from src.modules.timeline.infrastructure.persistence.django_timeline_repository import DjangoTimelineRepository
from src.modules.timeline.infrastructure.timeline_recorder import DefaultTimelineRecorder
from src.modules.shared.infrastructure.transactions.django_transaction_manager import DjangoTransactionManager


def recorder(ctx: TenantContext):
    return DefaultTimelineRecorder(DjangoTimelineRepository(company_id=ctx.company_id))


def transaction_manager():
    return DjangoTransactionManager()


def reminder_sync_service(ctx: TenantContext):
    return ReminderSyncService(DjangoReminderRepository(company_id=ctx.company_id))


def get_create_task_use_case(ctx: TenantContext) -> CreateTaskUseCase:
    return CreateTaskUseCase(
        DjangoTaskRepository(company_id=ctx.company_id, visible_to_user_id=ctx.visibility_user_id),
        DjangoUserRepository(company_id=ctx.company_id),
        DjangoLeadRepository(company_id=ctx.company_id, visible_to_user_id=ctx.visibility_user_id),
        DjangoContactRepository(company_id=ctx.company_id, visible_to_user_id=ctx.visibility_user_id),
        DjangoAccountRepository(company_id=ctx.company_id),
        recorder(ctx),
        transaction_manager(),
        reminder_sync_service(ctx),
    )


def get_task_use_case(ctx: TenantContext) -> GetTaskUseCase:
    return GetTaskUseCase(DjangoTaskRepository(company_id=ctx.company_id, visible_to_user_id=ctx.visibility_user_id))


def get_tasks_use_case(ctx: TenantContext) -> GetTasksUseCase:
    return GetTasksUseCase(DjangoTaskRepository(company_id=ctx.company_id, visible_to_user_id=ctx.visibility_user_id))


def get_update_task_use_case(ctx: TenantContext) -> UpdateTaskUseCase:
    return UpdateTaskUseCase(
        DjangoTaskRepository(company_id=ctx.company_id, visible_to_user_id=ctx.visibility_user_id),
        DjangoUserRepository(company_id=ctx.company_id),
        DjangoLeadRepository(company_id=ctx.company_id, visible_to_user_id=ctx.visibility_user_id),
        DjangoContactRepository(company_id=ctx.company_id, visible_to_user_id=ctx.visibility_user_id),
        DjangoAccountRepository(company_id=ctx.company_id),
        recorder(ctx),
        transaction_manager(),
        reminder_sync_service(ctx),
    )


def get_delete_task_use_case(ctx: TenantContext) -> DeleteTaskUseCase:
    return DeleteTaskUseCase(
        DjangoTaskRepository(company_id=ctx.company_id, visible_to_user_id=ctx.visibility_user_id),
        DjangoUserRepository(company_id=ctx.company_id),
        recorder(ctx),
        transaction_manager(),
        reminder_sync_service(ctx),
    )


def get_verify_task_use_case(ctx: TenantContext) -> VerifyTaskUseCase:
    return VerifyTaskUseCase(
        DjangoTaskRepository(company_id=ctx.company_id, visible_to_user_id=ctx.visibility_user_id),
        DjangoUserRepository(company_id=ctx.company_id),
        recorder(ctx),
        transaction_manager(),
    )


def get_bulk_verify_tasks_use_case(ctx: TenantContext) -> BulkVerifyTasksUseCase:
    return BulkVerifyTasksUseCase(
        DjangoTaskRepository(company_id=ctx.company_id, visible_to_user_id=ctx.visibility_user_id),
        DjangoUserRepository(company_id=ctx.company_id),
        recorder(ctx),
        transaction_manager(),
    )


def get_reopen_task_use_case(ctx: TenantContext) -> ReopenTaskUseCase:
    return ReopenTaskUseCase(
        DjangoTaskRepository(company_id=ctx.company_id, visible_to_user_id=ctx.visibility_user_id),
        DjangoUserRepository(company_id=ctx.company_id),
        recorder(ctx),
        transaction_manager(),
    )
