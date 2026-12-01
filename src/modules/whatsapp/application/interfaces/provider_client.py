from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class ProviderProbe:
    ok: bool
    total_chats: int | None
    message: str


@dataclass(frozen=True)
class ProviderChat:
    """The only provider fields we use. ``last_message`` is often the
    company's own auto-reply, so it is not proof the customer wrote last."""

    conversation_id: str
    phone_full: str
    first_message: str
    first_message_at: datetime | None
    last_message: str
    last_message_at: datetime | None


@dataclass(frozen=True)
class ProviderPage:
    chats: list[ProviderChat] = field(default_factory=list)
    # Rows without conversation_id or phone_full.
    invalid_rows: int = 0
    total: int = 0
    page: int = 1
    pages: int = 1


class ProviderError(Exception):
    """The provider could not be used. Fixed message: never the key or the
    response body."""

    def __init__(self, message: str = "The provider request failed."):
        super().__init__(message)


class ProviderAuthError(ProviderError):
    def __init__(self):
        super().__init__("The provider rejected the API key.")


class WhatsappProviderClient(ABC):
    @abstractmethod
    def probe(self, base_url: str, api_key: str) -> ProviderProbe:
        """One cheap read of the provider; never raises, never echoes the key."""

    @abstractmethod
    def fetch_page(self, base_url: str, api_key: str, page: int) -> ProviderPage:
        """One page of chats. Raises ProviderAuthError / ProviderError."""

    @abstractmethod
    def trigger_sync(self, base_url: str, api_key: str) -> None:
        """Ask the provider to refresh its own data. Raises like fetch_page."""
