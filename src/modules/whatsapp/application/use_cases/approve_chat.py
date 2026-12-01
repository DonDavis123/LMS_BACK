"""Approve one pending chat: it becomes a Lead (Part 3)."""

from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from django.utils import timezone

from src.modules.leads.application.dto.create_lead_dto import CreateLeadDTO
from src.modules.leads.application.use_cases.create_lead import CreateLeadUseCase
from src.modules.leads.domain.entities.lead import Lead
from src.modules.shared.application.dto.contact_point_match import (
    RECORD_LEAD,
    ContactPointMatch,
)
from src.modules.shared.application.interfaces.contact_point_directory import (
    ContactPointDirectory,
)
from src.modules.shared.application.interfaces.transaction_manager import (
    TransactionManager,
)
from src.modules.shared.application.services.duplicate_guard import (
    DuplicateContactPointError,
)
from src.modules.shared.application.tenant_context import TenantContext
from src.modules.timeline.application.interfaces.timeline_recorder import (
    TimelineRecorder,
)
from src.modules.whatsapp.application.dto.inbox_dto import ApproveSettings
from src.modules.whatsapp.application.interfaces.chat_repository import (
    WhatsappChatRepository,
)
from src.modules.whatsapp.application.interfaces.connection_repository import (
    WhatsappConnectionRepository,
)
from src.modules.whatsapp.application.services.owner_assigner import OwnerAssigner
from src.modules.whatsapp.application.use_cases._common import NOT_SET_UP
from src.modules.whatsapp.application.use_cases.chat_errors import (
    CHAT_NOT_FOUND,
    CODE_CLIENT_EXISTS,
    CODE_LEAD_EXISTS,
    ChatConflict,
)
from src.modules.whatsapp.domain.entities.whatsapp_chat import (
    ChatState,
    WhatsappChat,
)

EVENT_LEAD_CREATED_FROM_WHATSAPP = "LEAD_CREATED_FROM_WHATSAPP"
NAME_MAX_LENGTH = 255


@dataclass(frozen=True)
class ApproveResult:
    chat: WhatsappChat
    lead: Lead


def _conflict(match: ContactPointMatch) -> ChatConflict:
    matched = {"type": match.record_type, "id": match.record_id, "name": match.record_name}
    if match.record_type == RECORD_LEAD:
        return ChatConflict(
            "A lead with this phone number already exists. Merge the chat into it instead.",
            CODE_LEAD_EXISTS,
            matched,
        )
    return ChatConflict(
        "This phone number already belongs to a client, so the chat was marked as a client.",
        CODE_CLIENT_EXISTS,
        matched,
    )


class ApproveChatUseCase:
    def __init__(
        self,
        chat_repository: WhatsappChatRepository,
        connection_repository: WhatsappConnectionRepository,
        directory: ContactPointDirectory,
        owner_assigner: OwnerAssigner,
        create_lead_factory: Callable[[TenantContext], CreateLeadUseCase],
        recorder_factory: Callable[[TenantContext], TimelineRecorder],
        transaction_manager: TransactionManager,
    ):
        self.chat_repository = chat_repository
        self.connection_repository = connection_repository
        self.directory = directory
        self.owner_assigner = owner_assigner
        self.create_lead_factory = create_lead_factory
        self.recorder_factory = recorder_factory
        self.transaction_manager = transaction_manager

    def execute(
        self,
        chat_id: UUID,
        ctx: TenantContext,
        settings: ApproveSettings | None = None,
        batch_id: UUID | None = None,
    ) -> ApproveResult:
        settings = settings or ApproveSettings()
        name = self._clean_name(settings.name)

        def run():
            chat = self.chat_repository.get_for_update(chat_id)
            if chat is None:
                raise ValueError(CHAT_NOT_FOUND)
            if chat.state is not ChatState.PENDING:
                raise ValueError("Only pending chats can be approved.")

            match = self._existing_record(chat)
            if match is not None:
                return self._conflict_outcome(chat, match, ctx)

            # Locked: two approvals of one company never read the same
            # rotation pointer.
            connection = self.connection_repository.get_for_update()
            if connection is None:
                raise ValueError(NOT_SET_UP)
            owner_id, position = self.owner_assigner.assign(connection, settings.owner_id)

            dto = CreateLeadDTO(
                name=name or chat.temp_name,
                title=None,
                company_name=None,
                email=None,
                mobile_number=None,
                phone=chat.phone_e164,
                lead_source=settings.lead_source or connection.lead_source,
                lead_status=settings.lead_status or connection.default_status or None,
                industry=None,
                rating=None,
                website=None,
                number_of_employees=None,
                annual_revenue=None,
                owner_id=owner_id,
                address=None,
                city=None,
                state=None,
                country=None,
                postal_code=None,
                description=chat.first_message,
                whatsapp_conversation_id=chat.conversation_id,
                first_contacted_at=chat.first_message_at,
                name_pending=not name,
            )
            try:
                # The REVIEWING superadmin is the actor on the timeline.
                lead = self.create_lead_factory(ctx).execute(dto, ctx.user_id)
            except DuplicateContactPointError as error:
                # Raised before anything is written, so nothing to undo here.
                return self._conflict_outcome(chat, error.match, ctx)

            if position is not None:
                # Only now: a rotation owner was used AND the lead exists.
                self.connection_repository.set_last_assigned_position(position)

            chat.state = ChatState.APPROVED
            chat.lead_id = lead.id
            chat.reviewed_by_id = ctx.user_id
            chat.reviewed_at = timezone.now()
            chat.batch_id = batch_id
            saved = self.chat_repository.save(chat)

            self.recorder_factory(ctx).record(
                event_type=EVENT_LEAD_CREATED_FROM_WHATSAPP,
                actor_id=ctx.user_id,
                message="Created from WhatsApp chat",
                metadata={"chat_id": str(chat.id), "first_message": chat.first_message},
                targets=[("LEAD", lead.id)],
            )
            return ApproveResult(chat=saved, lead=lead)

        outcome = self.transaction_manager.execute(run)
        # Raised AFTER the transaction, so the CLIENT flag is committed.
        if isinstance(outcome, ChatConflict):
            raise outcome
        return outcome

    def _existing_record(self, chat: WhatsappChat) -> ContactPointMatch | None:
        matches = self.directory.find_matches(emails=[], phones=[chat.phone_e164])
        # A contact or account wins over a lead, like in the sync.
        other = next((m for m in matches if m.record_type != RECORD_LEAD), None)
        if other is not None:
            return other
        return next((m for m in matches if m.record_type == RECORD_LEAD), None)

    def _conflict_outcome(
        self, chat: WhatsappChat, match: ContactPointMatch, ctx: TenantContext
    ) -> ChatConflict:
        conflict = _conflict(match)
        if match.record_type != RECORD_LEAD:
            chat.state = ChatState.CLIENT
            chat.matched_record_type = match.record_type
            chat.matched_record_id = match.record_id
            chat.reviewed_by_id = ctx.user_id
            chat.reviewed_at = timezone.now()
            self.chat_repository.save(chat)
        return conflict

    @staticmethod
    def _clean_name(raw: str | None) -> str:
        if raw is None:
            return ""
        if not isinstance(raw, str):
            raise ValueError("name must be text.")
        name = " ".join(raw.split())
        if len(name) > NAME_MAX_LENGTH:
            raise ValueError(f"name cannot be longer than {NAME_MAX_LENGTH} characters.")
        return name
