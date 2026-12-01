from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class ProviderProbe:
    ok: bool
    total_chats: int | None
    message: str


class WhatsappProviderClient(ABC):
    @abstractmethod
    def probe(self, base_url: str, api_key: str) -> ProviderProbe:
        """One cheap read of the provider; never raises, never echoes the key."""
