from uuid import UUID

from src.modules.shared.application.interfaces.transaction_manager import TransactionManager
from src.modules.shared.application.services.admin_actor import is_admin_actor
from src.modules.tasks.application.interfaces.task_repository import TaskRepository
from src.modules.timeline.application.interfaces.timeline_recorder import TimelineRecorder
from src.modules.users.application.interfaces.user_repository import UserRepository
from src.modules.reminders.application.services.reminder_sync_service import ReminderSyncService


class DeleteTaskUseCase:

    def __init__(
        self,
        task_repository: TaskRepository,
        user_repository: UserRepository,
        timeline_recorder: TimelineRecorder,
        transaction_manager: TransactionManager,
        reminder_sync_service: ReminderSyncService | None = None,
    ):
        self.task_repository = task_repository
        self.user_repository = user_repository
        self.timeline_recorder = timeline_recorder
        self.transaction_manager = transaction_manager
        self.reminder_sync_service = reminder_sync_service

    def execute(self, task_id: UUID, current_user_id=None) -> None:
        task = self.task_repository.get_by_id(task_id)

        if task is None:
            raise ValueError("Task not found.")

        if task.is_verified and not is_admin_actor(
            self.user_repository, current_user_id
        ):
            raise ValueError("Only an admin can delete a verified task.")

        def deletion():
            targets = [("TASK", task.id)]

            if task.lead_id:
                targets.append(("LEAD", task.lead_id))
            if task.contact_id:
                targets.append(("CONTACT", task.contact_id))
            if task.account_id:
                targets.append(("ACCOUNT", task.account_id))

            task.soft_delete()
            self.task_repository.save(task)

            if self.reminder_sync_service is not None:
                self.reminder_sync_service.delete_for_task(task.id)

            self.timeline_recorder.record(
                event_type="TASK_DELETED",
                actor_id=current_user_id or task.owner_id,
                message=f"Task {task.subject} was deleted.",
                metadata={
                    "task_id": str(task.id),
                    "subject": task.subject,
                },
                targets=targets,
            )

        self.transaction_manager.execute(deletion)
