from src.modules.shared.application.interfaces.transaction_manager import TransactionManager
from src.modules.tasks.application.dto.bulk_verify_tasks import BulkVerifyTasksDTO
from src.modules.tasks.application.dto.verify_task import VerifyTaskDTO
from src.modules.tasks.application.interfaces.task_repository import TaskRepository
from src.modules.tasks.application.use_cases.verify_task import VerifyTaskUseCase
from src.modules.timeline.application.interfaces.timeline_recorder import TimelineRecorder
from src.modules.users.application.interfaces.user_repository import UserRepository
from src.modules.users.domain.entities.role import is_admin_role

MAX_BULK_VERIFY = 100


class BulkVerifyTasksUseCase:
    """Verify many tasks; one failing task never aborts the others.

    Every task is verified by :class:`VerifyTaskUseCase` in its own
    transaction. Returns ``{"verified": [ids], "skipped": [{"id", "reason"}]}``.
    """

    def __init__(
        self,
        task_repository: TaskRepository,
        user_repository: UserRepository,
        timeline_recorder: TimelineRecorder,
        transaction_manager: TransactionManager,
    ):
        self.user_repository = user_repository
        self.verify_task = VerifyTaskUseCase(
            task_repository,
            user_repository,
            timeline_recorder,
            transaction_manager,
        )

    def execute(self, data: BulkVerifyTasksDTO, current_user_id) -> dict:
        actor = self.user_repository.get_by_id(current_user_id)

        if actor is None or not is_admin_role(actor.role):
            raise ValueError("Only an admin can verify tasks.")

        # Same id twice is handled once, in the order it was first given.
        task_ids = list(dict.fromkeys(data.task_ids))

        if not task_ids:
            raise ValueError("Select at least one task to verify.")

        if len(task_ids) > MAX_BULK_VERIFY:
            raise ValueError(
                f"You can verify at most {MAX_BULK_VERIFY} tasks at once."
            )

        verified: list = []
        skipped: list[dict] = []

        for task_id in task_ids:
            try:
                self.verify_task.execute(
                    VerifyTaskDTO(task_id=task_id, note=data.note),
                    current_user_id,
                )
            except ValueError as error:
                skipped.append({"id": task_id, "reason": str(error)})
            else:
                verified.append(task_id)

        return {"verified": verified, "skipped": skipped}
