from src.modules.tasks.application.dto.create_task import CreateTaskDTO
from src.modules.tasks.application.interfaces.task_repository import (
    TaskRepository,
)
from src.modules.tasks.domain.entities.task import Task
from src.modules.tasks.domain.enums.task_status import TaskStatus
from src.modules.reminders.application.services.reminder_sync_service import ReminderSyncService
from src.modules.accounts.application.interfaces.account_repository import (
    AccountRepository,
)
from src.modules.contacts.application.interfaces.contact_repository import (
    ContactRepository,
)
from src.modules.leads.application.interfaces.lead_repository import LeadRepository
from src.modules.users.application.interfaces.user_repository import UserRepository
from src.modules.users.domain.entities.role import is_owner_role
from src.modules.shared.application.services.restricted_actor import is_restricted_actor
from src.modules.timeline.application.interfaces.timeline_recorder import TimelineRecorder
from src.modules.shared.application.interfaces.transaction_manager import TransactionManager


class CreateTaskUseCase:

    def __init__(
        self,
        task_repository: TaskRepository,
        user_repository: UserRepository,
        lead_repository: LeadRepository,
        contact_repository: ContactRepository,
        account_repository: AccountRepository,
        timeline_recorder: TimelineRecorder,
        transaction_manager: TransactionManager,
        reminder_sync_service: ReminderSyncService | None = None,
    ):
        self.task_repository = task_repository
        self.user_repository = user_repository
        self.lead_repository = lead_repository
        self.contact_repository = contact_repository
        self.account_repository = account_repository
        self.timeline_recorder = timeline_recorder
        self.transaction_manager = transaction_manager
        self.reminder_sync_service = reminder_sync_service

    def execute(
        self,
        data: CreateTaskDTO,
    ) -> Task:
        if not data.subject:
            raise ValueError("Task subject is required.")

        if data.owner_id is None:
            raise ValueError("Task owner is required.")

        if data.created_by_id is None:
            raise ValueError("Task creator is required.")

        owner = self.user_repository.get_by_id(data.owner_id)

        if owner is None:
            raise ValueError("Task owner does not exist.")

        if not owner.is_active:
            raise ValueError("Task owner is inactive.")

        if not is_owner_role(owner.role):
            raise ValueError(
                "Task owner must be an ADMIN, SUPERADMIN or RELATIONSHIP_MANAGER."
            )

        # A Relationship Manager creates tasks for themselves only: they own
        # them and cannot hand them to anyone else.
        if is_restricted_actor(self.user_repository, data.created_by_id):
            if data.owner_id != data.created_by_id:
                raise ValueError("You can only create tasks that you own.")
            if data.assigned_to_id is not None:
                raise ValueError("You are not allowed to assign tasks.")

        if data.assigned_to_id is not None:
            assignee = self.user_repository.get_by_id(data.assigned_to_id)

            if assignee is None or assignee.is_deleted:
                raise ValueError("Assigned user does not exist.")

            if not assignee.is_active:
                raise ValueError("Assigned user is inactive.")

            if data.assigned_to_id == data.created_by_id:
                raise ValueError("A task cannot be assigned to yourself.")

        creator = self.user_repository.get_by_id(data.created_by_id)

        if creator is None:
            raise ValueError("Task creator does not exist.")

        if not creator.is_active:
            raise ValueError("Task creator is inactive.")

        if data.lead_id is not None and data.contact_id is not None:
            raise ValueError(
                "Task cannot be associated with both a lead and a contact."
            )

        if data.lead_id is not None and data.account_id is not None:
            raise ValueError(
                "Task associated with a lead cannot have a company."
            )

        if data.account_id is not None and data.contact_id is None:
            raise ValueError(
                "Task company requires an associated contact."
            )

        if data.lead_id is not None:
            lead = self.lead_repository.get_by_id(data.lead_id)

            if lead is None or lead.is_deleted:
                raise ValueError("Selected lead not found.")

        if data.contact_id is not None:
            contact = self.contact_repository.get_by_id(data.contact_id)

            if contact is None or contact.is_deleted:
                raise ValueError("Selected contact not found.")

        if data.account_id is not None:
            account = self.account_repository.get_by_id(data.account_id)

            if account is None or account.is_deleted:
                raise ValueError("Selected company not found.")

        task = Task.create(
            subject=data.subject,
            owner_id=data.owner_id,
            created_by_id=data.created_by_id,
            due_date=data.due_date,
            priority=data.priority,
            reminder_at=data.reminder_at,
            lead_id=data.lead_id,
            contact_id=data.contact_id,
            account_id=data.account_id,
            status=data.status,
            description=data.description,
            assigned_to_id=data.assigned_to_id,
        )

        if task.status == TaskStatus.COMPLETED:
            task.mark_completed(data.created_by_id)

        def creation():
            saved = self.task_repository.save(task)

            if self.reminder_sync_service is not None:
                self.reminder_sync_service.sync_task(saved)

            targets = [("TASK", saved.id)]
            if saved.lead_id:
                targets.append(("LEAD", saved.lead_id))
            if saved.contact_id:
                targets.append(("CONTACT", saved.contact_id))
            if saved.account_id:
                targets.append(("ACCOUNT", saved.account_id))

            self.timeline_recorder.record(
                event_type="TASK_CREATED",
                actor_id=saved.created_by_id,
                message=f"Task {saved.subject} was created.",
                metadata={
                    "task_id": str(saved.id),
                    "subject": saved.subject,
                },
                targets=targets,
            )
            return saved
        return self.transaction_manager.execute(creation)
