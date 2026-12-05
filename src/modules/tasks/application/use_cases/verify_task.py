from src.modules.shared.application.interfaces.transaction_manager import TransactionManager
from src.modules.tasks.application.dto.verify_task import VerifyTaskDTO
from src.modules.tasks.application.interfaces.task_repository import TaskRepository
from src.modules.tasks.domain.entities.task import Task
from src.modules.timeline.application.interfaces.timeline_recorder import TimelineRecorder
from src.modules.users.application.interfaces.user_repository import UserRepository
from src.modules.users.domain.entities.role import is_admin_role


class VerifyTaskUseCase:
    """An admin verifies (closes) a completed task."""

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

    def execute(self, data: VerifyTaskDTO, current_user_id) -> Task:
        actor = self.user_repository.get_by_id(current_user_id)

        if actor is None or not is_admin_role(actor.role):
            raise ValueError("Only an admin can verify tasks.")

        note = (data.note or "").strip() or None

        def verification():
            task = self.task_repository.get_by_id(data.task_id)

            if task is None or task.is_deleted:
                raise ValueError("Task not found.")

            # No self-verification block: an admin may verify their own work.
            task.verify(current_user_id, note)
            saved = self.task_repository.save(task)

            targets = [("TASK", saved.id)]
            if saved.lead_id:
                targets.append(("LEAD", saved.lead_id))
            if saved.contact_id:
                targets.append(("CONTACT", saved.contact_id))
            if saved.account_id:
                targets.append(("ACCOUNT", saved.account_id))

            self.timeline_recorder.record(
                event_type="TASK_VERIFIED",
                actor_id=current_user_id,
                message=f"Task {saved.subject} was verified and closed.",
                metadata={
                    "task_id": str(saved.id),
                    "subject": saved.subject,
                    "note": note,
                },
                targets=targets,
            )
            return saved

        return self.transaction_manager.execute(verification)
