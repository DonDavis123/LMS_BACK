from abc import ABC, abstractmethod
from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from src.modules.whatsapp.domain.entities.whatsapp_chat import WhatsappChat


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
