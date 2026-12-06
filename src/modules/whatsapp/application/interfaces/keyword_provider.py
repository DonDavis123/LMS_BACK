"""The inbox keyword filter: the options the UI shows and the lookup that turns
one picked keyword into conversation ids.

Two different services are behind this, with two different keys:

* the keyword CATALOG (faigen service, one global key) lists the options;
* the keyword LOOKUP asks the company's own leads provider (the company's
  stored key) which conversations carry a keyword.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from src.modules.whatsapp.application.interfaces.provider_client import ProviderError

KEYWORD_NOT_RESOLVED = "The keyword filter could not be applied."


@dataclass(frozen=True)
class KeywordOption:
    keyword: str
    conversations: int
    last_matched_at: datetime | None


class KeywordCatalogNotConfigured(ProviderError):
    def __init__(self):
        super().__init__("The keyword filter is not configured.")


class KeywordServiceAuthError(ProviderError):
    """The faigen service refused its key. Not ProviderAuthError: that message
    is about a company's leads connection key."""

    def __init__(self):
        super().__init__("The keyword service rejected its API key.")


class KeywordCatalog(ABC):
    @abstractmethod
    def list_keywords(self, company_id: UUID) -> list[KeywordOption]:
        """The keyword options this company may use (empty when none).

        Raises KeywordCatalogNotConfigured / KeywordServiceAuthError /
        ProviderError. Messages never contain the key or a response body.
        """


class ConversationKeywordLookup(ABC):
    @abstractmethod
    def conversation_ids_for_keyword(
        self, base_url: str, api_key: str, keyword: str
    ) -> frozenset[str]:
        """EVERY conversation id that carries the keyword, never a partial set.

        Raises ProviderAuthError / ProviderError when the full set cannot be
        read.
        """
