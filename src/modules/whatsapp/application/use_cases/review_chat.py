"""Reject, restore and merge one chat (Part 3)."""

from collections.abc import Callable
from uuid import UUID

from django.utils import timezone

from src.modules.leads.application.dto.update_lead import UpdateLeadDTO
from src.modules.leads.application.interfaces.lead_repository import LeadRepository
from src.modules.leads.application.use_cases.update_lead import UpdateLeadUseCase
from src.modules.shared.application.interfaces.transaction_manager import (
    TransactionManager,
)
from src.modules.shared.application.tenant_context import TenantContext
from src.modules.timeline.application.interfaces.timeline_recorder import (
    TimelineRecorder,
)
from src.modules.whatsapp.application.interfaces.chat_repository import (
    WhatsappChatRepository,
)
from src.modules.whatsapp.application.use_cases.chat_errors import CHAT_NOT_FOUND
from src.modules.whatsapp.domain.entities.whatsapp_chat import (
    ChatState,
    RejectReason,
    WhatsappChat,
)

EVENT_LEAD_WHATSAPP_MERGED = "LEAD_WHATSAPP_MERGED"
NOTE_MAX_LENGTH = 1000


def parse_reject_reason(raw) -> RejectReason:
    try:
        return RejectReason(str(raw).strip().upper())
    except ValueError:
        allowed = ", ".join(reason.value for reason in RejectReason)
        raise ValueError(f"reason must be one of: {allowed}.") from None


def clean_reject_note(reason: RejectReason, note) -> str:
    text = (note or "").strip() if isinstance(note, str) or note is None else None
    if text is None:
        raise ValueError("note must be text.")
    if len(text) > NOTE_MAX_LENGTH:
        raise ValueError(f"note cannot be longer than {NOTE_MAX_LENGTH} characters.")
    if reason is RejectReason.OTHER and not text:
        raise ValueError("A note is required when the reason is OTHER.")
    return text


def _stamp(chat: WhatsappChat, ctx: TenantContext) -> None:
    chat.reviewed_by_id = ctx.user_id
    chat.reviewed_at = timezone.now()


class RejectChatUseCase:
    def __init__(
        self,
        chat_repository: WhatsappChatRepository,
        transaction_manager: TransactionManager,
    ):
        self.chat_repository = chat_repository
        self.transaction_manager = transaction_manager

    def execute(
        self,
        chat_id: UUID,
        ctx: TenantContext,
        reason,
        note=None,
        batch_id: UUID | None = None,
    ) -> WhatsappChat:
        parsed = parse_reject_reason(reason)
        text = clean_reject_note(parsed, note)

        def run():
            chat = self.chat_repository.get_for_update(chat_id)
            if chat is None:
                raise ValueError(CHAT_NOT_FOUND)
            if chat.state is not ChatState.PENDING:
                raise ValueError("Only pending chats can be rejected.")
            chat.state = ChatState.REJECTED
            chat.reject_reason = parsed.value
            chat.reject_note = text
            chat.batch_id = batch_id
            _stamp(chat, ctx)
            return self.chat_repository.save(chat)

        return self.transaction_manager.execute(run)


class RestoreChatUseCase:
    """REJECTED -> PENDING."""

    def __init__(
        self,
        chat_repository: WhatsappChatRepository,
        transaction_manager: TransactionManager,
    ):
        self.chat_repository = chat_repository
        self.transaction_manager = transaction_manager

    def execute(self, chat_id: UUID, ctx: TenantContext) -> WhatsappChat:
        def run():
            chat = self.chat_repository.get_for_update(chat_id)
            if chat is None:
                raise ValueError(CHAT_NOT_FOUND)
            if chat.state is not ChatState.REJECTED:
                raise ValueError("Only rejected chats can be restored.")
            chat.state = ChatState.PENDING
            chat.reject_reason = ""
            chat.reject_note = ""
            chat.batch_id = None
            chat.lead_id = None
            _stamp(chat, ctx)
            return self.chat_repository.save(chat)

        return self.transaction_manager.execute(run)


class MergeChatUseCase:
    """Add the chat's first message to an existing lead's description."""

    def __init__(
        self,
        chat_repository: WhatsappChatRepository,
        lead_repository: LeadRepository,
        update_lead_factory: Callable[[TenantContext], UpdateLeadUseCase],
        recorder_factory: Callable[[TenantContext], TimelineRecorder],
        transaction_manager: TransactionManager,
    ):
        self.chat_repository = chat_repository
        self.lead_repository = lead_repository
        self.update_lead_factory = update_lead_factory
        self.recorder_factory = recorder_factory
        self.transaction_manager = transaction_manager

    def execute(self, chat_id: UUID, lead_id: UUID, ctx: TenantContext) -> WhatsappChat:
        def run():
            chat = self.chat_repository.get_for_update(chat_id)
            if chat is None:
                raise ValueError(CHAT_NOT_FOUND)
            if chat.state is not ChatState.PENDING:
                raise ValueError("Only pending chats can be merged.")

            # The repository is pinned to this company, so another company's
            # lead is simply "not found".
            lead = self.lead_repository.get_by_id(lead_id)
            if lead is None or lead.is_deleted:
                raise ValueError("Lead not found.")
            if lead.is_converted:
                raise ValueError("This lead has been converted and cannot be merged into.")

            message = (chat.first_message or "").strip()
            if message:
                separator = f"--- {timezone.localdate():%d %b %Y} ---"
                old = lead.description or ""
                description = (
                    f"{old}\n\n{separator}\n{message}"
                    if old.strip()
                    else f"{separator}\n{message}"
                )
                # ONLY the description: never status, notes or owner.
                self.update_lead_factory(ctx).execute(
                    UpdateLeadDTO(lead_id=lead.id, description=description),
                    ctx.user_id,
                )

            chat.state = ChatState.MERGED
            chat.lead_id = lead.id
            _stamp(chat, ctx)
            saved = self.chat_repository.save(chat)

            self.recorder_factory(ctx).record(
                event_type=EVENT_LEAD_WHATSAPP_MERGED,
                actor_id=ctx.user_id,
                message="WhatsApp chat merged into this lead",
                metadata={"chat_id": str(chat.id), "first_message": chat.first_message},
                targets=[("LEAD", lead.id)],
            )
            return saved

        return self.transaction_manager.execute(run)
