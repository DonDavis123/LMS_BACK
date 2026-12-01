from abc import ABC, abstractmethod
from datetime import datetime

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


    # ------------------------------------------------------------ sync (Part 2)
    # None of these go through save(), which does not write these fields.

    @abstractmethod
    def try_acquire_sync_lease(self, max_age_minutes: int = 10) -> bool:
        """Atomically claim the sync lease; False when a fresh one is held."""

    @abstractmethod
    def release_sync_lease(self) -> None:
        ...

    @abstractmethod
    def allocate_lead_numbers(self, count: int) -> int:
        """Reserve ``count`` numbers and return the first one.

        Locks the connection row, so it must run inside the caller's
        transaction. Numbers are never handed out twice.
        """

    @abstractmethod
    def record_sync_result(self, status: str, summary: dict, at: datetime) -> None:
        ...

    @abstractmethod
    def confirm_first_import(self, at: datetime) -> None:
        ...

    @abstractmethod
    def add_sync_log(
        self,
        *,
        status: str,
        found: int,
        created: int,
        updated: int,
        skipped_clients: int,
        possible_merges: int,
        failed: int,
        error_message: str,
        started_at: datetime,
        finished_at: datetime,
    ) -> dict:
        """Store one sync log; returns the same keys list_sync_logs returns."""

    # ------------------------------------------------------------ inbox (Part 3)

    @abstractmethod
    def set_last_assigned_position(self, position: int) -> None:
        """Move the rotation pointer with one atomic UPDATE."""
