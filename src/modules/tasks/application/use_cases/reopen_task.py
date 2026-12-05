from src.modules.shared.application.interfaces.transaction_manager import TransactionManager
from src.modules.tasks.application.dto.reopen_task import ReopenTaskDTO
from src.modules.tasks.application.interfaces.task_repository import TaskRepository
from src.modules.tasks.domain.entities.task import Task
from src.modules.timeline.application.interfaces.timeline_recorder import TimelineRecorder
from src.modules.users.application.interfaces.user_repository import UserRepository
from src.modules.users.domain.entities.role import is_admin_role


class ReopenTaskUseCase:
    """An admin reopens a verified task, which clears its verification."""

    def __init__(
        self,
        task_repository: TaskRepository,
        user_repository: UserRepository,
        timeline_recorder: TimelineRecorder,
        transaction_manager: TransactionManager,
    ):
        self.task_repository = task_repository
        self.user_repository = user_repository
        self.timeline_recorder = timeline_recorder
        self.transaction_manager = transaction_manager

    def execute(self, data: ReopenTaskDTO, current_user_id) -> Task:
        actor = self.user_repository.get_by_id(current_user_id)

        if actor is None or not is_admin_role(actor.role):
            raise ValueError("Only an admin can reopen a verified task.")

        def reopening():
            task = self.task_repository.get_by_id(data.task_id)

            if task is None or task.is_deleted:
                raise ValueError("Task not found.")

            task.reopen_verified(data.status)
            saved = self.task_repository.save(task)

            targets = [("TASK", saved.id)]
            if saved.lead_id:
                targets.append(("LEAD", saved.lead_id))
            if saved.contact_id:
                targets.append(("CONTACT", saved.contact_id))
            if saved.account_id:
                targets.append(("ACCOUNT", saved.account_id))

            self.timeline_recorder.record(
                event_type="TASK_REOPENED",
                actor_id=current_user_id,
                message=(
                    f"Task {saved.subject} was reopened "
                    f"({saved.status.value})."
                ),
                metadata={
                    "task_id": str(saved.id),
                    "subject": saved.subject,
                    "status": saved.status.value,
                },
                targets=targets,
            )
            return saved

        return self.transaction_manager.execute(reopening)
