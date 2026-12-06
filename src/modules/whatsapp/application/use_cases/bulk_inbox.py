"""Bulk approve / reject with safeguards, and undo (Part 3).

Synchronous on purpose (no Celery). The server always resolves the target set
from stored rows; nothing the browser loaded is trusted.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from django.utils import timezone

from src.modules.leads.application.interfaces.lead_repository import LeadRepository
from src.modules.leads.application.use_cases.delete_lead import DeleteLeadUseCase
from src.modules.shared.application.interfaces.transaction_manager import (
    TransactionManager,
)
from src.modules.shared.application.tenant_context import TenantContext
from src.modules.whatsapp.application.dto.inbox_dto import (
    ApproveSettings,
    BulkCandidate,
    BulkSelection,
)
from src.modules.whatsapp.application.interfaces.bulk_batch_repository import (
    WhatsappBulkBatchRepository,
)
from src.modules.whatsapp.application.interfaces.chat_repository import (
    WhatsappChatRepository,
)
from src.modules.whatsapp.application.interfaces.connection_repository import (
    WhatsappConnectionRepository,
)
from src.modules.whatsapp.application.services.owner_assigner import OwnerAssigner
from src.modules.whatsapp.application.use_cases._common import (
    NOT_SET_UP,
    ConflictError,
)
from src.modules.whatsapp.application.use_cases.approve_chat import ApproveChatUseCase
from src.modules.whatsapp.application.use_cases.chat_errors import (
    BATCH_NOT_FOUND,
    CODE_CLIENT_EXISTS,
    ChatConflict,
    CountChanged,
)
from src.modules.whatsapp.application.use_cases.review_chat import (
    RejectChatUseCase,
    RestoreChatUseCase,
    clean_reject_note,
    parse_reject_reason,
)
from src.modules.whatsapp.domain.entities.whatsapp_chat import ChatState

logger = logging.getLogger(__name__)

ACTION_APPROVE = "approve"
ACTION_REJECT = "reject"

CHUNK_SIZE = 50
SNAPSHOT_IDS = 20
UNTOUCHED_SECONDS = 5

TOO_MANY = "Too many chats. Narrow the filter."
NOTHING_TO_DO = "There are no chats to process."
ALREADY_UNDONE = "This batch was already undone."


@dataclass(frozen=True)
class BulkSettings:
    """What the reviewer chose for the whole run."""

    # approve
    owner_id: UUID | None = None
    use_default_assignment: bool = False
    lead_status: str | None = None
    lead_source: str | None = None
    # reject
    reason: str | None = None
    note: str | None = None
    # both
    confirm_count: int | None = None


@dataclass(frozen=True)
class BulkPlan:
    total_matched: int
    actionable: list[UUID]
    possible_duplicates_skipped: int
    skipped_clients: int
    skipped_not_pending: int
    action: str

    @property
    def will_create(self) -> int:
        return len(self.actionable) if self.action == ACTION_APPROVE else 0


def build_plan(selection: BulkSelection, rows: list[BulkCandidate]) -> BulkPlan:
    actionable: list[UUID] = []
    duplicates = clients = not_pending = 0
    for row in rows:
        if row.state is ChatState.CLIENT:
            clients += 1  # read-only, always skipped
        elif row.state is not ChatState.PENDING:
            not_pending += 1
        elif selection.action == ACTION_APPROVE and row.matched_record_type == "lead":
            duplicates += 1  # skipped, never auto-merged
        else:
            actionable.append(row.id)
    return BulkPlan(
        total_matched=len(rows),
        actionable=actionable,
        possible_duplicates_skipped=duplicates,
        skipped_clients=clients,
        skipped_not_pending=not_pending,
        action=selection.action,
    )


class BulkPreviewUseCase:
    def __init__(self, chat_repository: WhatsappChatRepository, max_action: int):
        self.chat_repository = chat_repository
        self.max_action = max_action

    def execute(self, selection: BulkSelection) -> dict:
        plan = build_plan(selection, self.chat_repository.select_for_bulk(selection))
        return {
            "total_matched": plan.total_matched,
            "actionable": len(plan.actionable),
            "will_create": plan.will_create,
            "possible_duplicates_skipped": plan.possible_duplicates_skipped,
            "skipped_clients": plan.skipped_clients,
            "skipped_not_pending": plan.skipped_not_pending,
            "over_cap": len(plan.actionable) > self.max_action,
            "cap": self.max_action,
        }


def _snapshot(selection: BulkSelection, settings: BulkSettings) -> dict:
    filters = selection.filters
    return {
        "action": selection.action,
        "select_all_matching": selection.select_all_matching,
        "ids": [str(i) for i in selection.ids[:SNAPSHOT_IDS]],
        "ids_total": len(selection.ids),
        "excluded_ids": [str(i) for i in selection.excluded_ids[:SNAPSHOT_IDS]],
        "excluded_total": len(selection.excluded_ids),
        "filters": {
            "search": filters.search,
            "date_from": filters.date_from.isoformat() if filters.date_from else None,
            "date_to": filters.date_to.isoformat() if filters.date_to else None,
            "possible_duplicate": filters.possible_duplicate,
            "keyword": filters.keyword,
        },
        "settings": {
            "owner_id": str(settings.owner_id) if settings.owner_id else None,
            "use_default_assignment": settings.use_default_assignment,
            "lead_status": settings.lead_status,
            "lead_source": settings.lead_source,
            "reason": settings.reason,
            "note": settings.note,
        },
    }


class BulkExecuteUseCase:
    def __init__(
        self,
        batch_repository: WhatsappBulkBatchRepository,
        chat_repository: WhatsappChatRepository,
        connection_repository: WhatsappConnectionRepository,
        owner_assigner: OwnerAssigner,
        approve: ApproveChatUseCase,
        reject: RejectChatUseCase,
        max_action: int,
    ):
        self.batch_repository = batch_repository
        self.chat_repository = chat_repository
        self.connection_repository = connection_repository
        self.owner_assigner = owner_assigner
        self.approve = approve
        self.reject = reject
        self.max_action = max_action

    def execute(
        self, selection: BulkSelection, settings: BulkSettings, ctx: TenantContext
    ) -> dict:
        # Bad settings fail BEFORE anything is created.
        approve_settings, reject_args = self._check_settings(selection, settings)

        plan = build_plan(selection, self.chat_repository.select_for_bulk(selection))
        actionable = len(plan.actionable)
        if settings.confirm_count != actionable:
            raise CountChanged(actionable)
        if actionable > self.max_action:
            raise ValueError(TOO_MANY)
        if actionable == 0:
            raise ValueError(NOTHING_TO_DO)

        batch = self.batch_repository.create(
            actor_id=ctx.user_id,
            action=selection.action.upper(),
            filter_snapshot=_snapshot(selection, settings),
        )

        created = rejected = failed_count = 0
        duplicates = plan.possible_duplicates_skipped
        clients = plan.skipped_clients
        failures: list[dict] = []

        for start in range(0, actionable, CHUNK_SIZE):
            for chat_id in plan.actionable[start : start + CHUNK_SIZE]:
                try:
                    if selection.action == ACTION_APPROVE:
                        self.approve.execute(chat_id, ctx, approve_settings, batch.id)
                        created += 1
                    else:
                        self.reject.execute(chat_id, ctx, *reject_args, batch_id=batch.id)
                        rejected += 1
                except ChatConflict as conflict:
                    if conflict.code == CODE_CLIENT_EXISTS:
                        clients += 1
                    else:
                        duplicates += 1
                except ValueError as error:
                    failed_count += 1
                    failures.append({"chat_id": str(chat_id), "reason": str(error)})
                except Exception:
                    logger.exception("Bulk %s failed for chat %s", selection.action, chat_id)
                    failed_count += 1
                    failures.append({"chat_id": str(chat_id), "reason": "Unexpected error."})

        counts = {
            "created": created,
            "rejected": rejected,
            "possible_duplicates_skipped": duplicates,
            "clients_skipped": clients,
            "skipped_not_pending": plan.skipped_not_pending,
            "failed": failed_count,
        }
        self.batch_repository.set_counts(batch.id, counts)
        return {
            "batch_id": batch.id,
            "created": created,
            "rejected": rejected,
            "possible_duplicates_skipped": duplicates,
            "clients_skipped": clients,
            "failed": failed_count,
            "failures": failures,
        }

    def _check_settings(self, selection: BulkSelection, settings: BulkSettings):
        if selection.action == ACTION_APPROVE:
            if (settings.owner_id is None) == (not settings.use_default_assignment):
                raise ValueError("Choose either owner_id or use_default_assignment.")
            connection = self.connection_repository.get()
            if connection is None:
                raise ValueError(NOT_SET_UP)
            # Fails early when no owner can be assigned at all.
            self.owner_assigner.assign(connection, settings.owner_id)
            return (
                ApproveSettings(
                    owner_id=settings.owner_id,
                    lead_status=settings.lead_status,
                    lead_source=settings.lead_source,
                ),
                (),
            )
        reason = parse_reject_reason(settings.reason)
        note = clean_reject_note(reason, settings.note)
        return None, (reason.value, note)


class UndoBulkBatchUseCase:
    def __init__(
        self,
        batch_repository: WhatsappBulkBatchRepository,
        chat_repository: WhatsappChatRepository,
        lead_repository: LeadRepository,
        restore: RestoreChatUseCase,
        delete_lead_factory: Callable[[TenantContext], DeleteLeadUseCase],
        transaction_manager: TransactionManager,
    ):
        self.batch_repository = batch_repository
        self.chat_repository = chat_repository
        self.lead_repository = lead_repository
        self.restore = restore
        self.delete_lead_factory = delete_lead_factory
        self.transaction_manager = transaction_manager

    def execute(self, batch_id: UUID, ctx: TenantContext) -> dict:
        def run():
            batch = self.batch_repository.get_for_update(batch_id)
            if batch is None:
                raise ValueError(BATCH_NOT_FOUND)
            if batch.undone_at is not None:
                raise ConflictError(ALREADY_UNDONE)

            if batch.action == "REJECT":
                result = self._undo_reject(batch_id, ctx)
            else:
                result = self._undo_approve(batch_id, ctx)
            self.batch_repository.mark_undone(batch_id, timezone.now())
            return result

        return self.transaction_manager.execute(run)

    def _undo_reject(self, batch_id: UUID, ctx: TenantContext) -> dict:
        undone = 0
        for chat in self.chat_repository.list_by_batch(batch_id, ChatState.REJECTED):
            self.restore.execute(chat.id, ctx)
            undone += 1
        return {"undone": undone, "not_undone": []}

    def _undo_approve(self, batch_id: UUID, ctx: TenantContext) -> dict:
        undone = 0
        not_undone: list[dict] = []
        delete_lead = self.delete_lead_factory(ctx)

        for chat in self.chat_repository.list_by_batch(batch_id, ChatState.APPROVED):
            reason = self._why_not_untouched(chat.lead_id)
            if reason is not None:
                not_undone.append(
                    {"lead_id": chat.lead_id, "chat_id": chat.id, "reason": reason}
                )
                continue

            try:
                delete_lead.execute(chat.lead_id)
            except ValueError as error:
                not_undone.append(
                    {"lead_id": chat.lead_id, "chat_id": chat.id, "reason": str(error)}
                )
                continue
            chat.state = ChatState.PENDING
            chat.lead_id = None
            chat.batch_id = None
            chat.reviewed_by_id = ctx.user_id
            chat.reviewed_at = timezone.now()
            self.chat_repository.save(chat)
            undone += 1
        return {"undone": undone, "not_undone": not_undone}

    def _why_not_untouched(self, lead_id: UUID | None) -> str | None:
        """None when the lead is still exactly as approval created it.

        The only edit check is updated_at - created_at <= 5 seconds: the
        tasks / calls repositories have no cheap exists-by-lead check.
        """
        lead = self.lead_repository.get_by_id(lead_id) if lead_id else None
        if lead is None or lead.is_deleted:
            return "The lead no longer exists."
        if lead.is_converted:
            return "The lead was converted."
        if lead.updated_at - lead.created_at > timedelta(seconds=UNTOUCHED_SECONDS):
            return "The lead was edited after approval."
        return None
