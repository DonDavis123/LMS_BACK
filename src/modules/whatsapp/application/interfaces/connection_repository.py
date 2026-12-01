from abc import ABC, abstractmethod

from src.modules.whatsapp.domain.entities.whatsapp_connection import (
    WhatsappConnection,
)


class KeyAlreadyLinkedError(ValueError):
    """The provider key already belongs to another company."""

    def __init__(self):
        super().__init__("This API key is already linked to another company.")


class WhatsappConnectionRepository(ABC):
    """The connection of ONE company (the implementation is scoped to it)."""

    @abstractmethod
    def get(self) -> WhatsappConnection | None:
        ...

    @abstractmethod
    def get_for_update(self) -> WhatsappConnection | None:
        """Same as get(), locking the row until the transaction ends."""

    @abstractmethod
    def save(self, connection: WhatsappConnection) -> WhatsappConnection:
        """Insert or update this company's connection.

        Raises KeyAlreadyLinkedError when the key fingerprint belongs to
        another company.
        """

    @abstractmethod
    def fingerprint_used_by_other_company(self, fingerprint: str) -> bool:
        """The one deliberate cross-tenant read: is this key linked elsewhere?

        Returns only a boolean, never anything about the other company.
        """

    @abstractmethod
    def list_sync_logs(self, limit: int = 50) -> list[dict]:
        ...
