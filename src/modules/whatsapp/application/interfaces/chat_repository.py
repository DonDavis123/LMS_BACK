from abc import ABC, abstractmethod
from collections.abc import Sequence
from datetime import date, datetime
from uuid import UUID

from src.modules.whatsapp.application.dto.inbox_dto import (
    BulkCandidate,
    BulkSelection,
    InboxItem,
    InboxPage,
    InboxQuery,
)
from src.modules.whatsapp.domain.entities.whatsapp_chat import (
    ChatState,
    WhatsappChat,
)


class ChatAlreadyExistsError(Exception):
    """This company already has a chat with that conversation_id."""


class WhatsappChatRepository(ABC):
    """The holding-inbox chats of ONE company (the implementation is scoped)."""

    @abstractmethod
    def get_by_conversation_ids(
        self, conversation_ids: Sequence[str]
    ) -> dict[str, WhatsappChat]:
        ...

    @abstractmethod
    def add(self, chat: WhatsappChat, connection_id: UUID) -> WhatsappChat:
        """Insert a chat for this company and connection.

        Raises ChatAlreadyExistsError when the conversation is already stored.
        """

    @abstractmethod
    def update_last_message(
        self, chat_id: UUID, last_message: str, last_message_at: datetime | None
    ) -> None:
        """Touches ONLY last_message and last_message_at."""

    # ----------------------------------------------------------- inbox (Part 3)

    @abstractmethod
    def get(self, chat_id: UUID) -> WhatsappChat | None:
        """None for an unknown id or a chat of another company."""

    @abstractmethod
    def get_for_update(self, chat_id: UUID) -> WhatsappChat | None:
        """Same as get(), locking the row until the transaction ends."""

    @abstractmethod
    def get_item(self, chat_id: UUID) -> InboxItem | None:
        """The chat with the joined lead / reviewer names."""

    @abstractmethod
    def save(self, chat: WhatsappChat) -> WhatsappChat:
        """Writes ONLY state, reject_reason, reject_note, matched_record_*,
        lead_id, reviewed_by_id, reviewed_at and batch_id."""

    @abstractmethod
    def list_inbox(self, query: InboxQuery) -> InboxPage:
        ...

    @abstractmethod
    def counts_by_state(
        self,
        date_from: date | None = None,
        date_to: date | None = None,
        conversation_ids: Sequence[str] | None = None,
    ) -> dict[ChatState, int]:
        """Every state (0 when empty), from ONE grouped query. The optional
        inclusive dates narrow it to chats whose first message is in range;
        ``conversation_ids`` to those conversations (None = no narrowing,
        an empty sequence = nothing)."""

    @abstractmethod
    def select_for_bulk(self, selection: BulkSelection) -> list[BulkCandidate]:
        """The stored rows a bulk selection targets, ordered by
        first_message_at then id. select_all_matching forces PENDING."""

    @abstractmethod
    def list_by_batch(self, batch_id: UUID, state: ChatState) -> list[WhatsappChat]:
        """Chats of one batch in one state, locked, ordered by first_message_at."""
