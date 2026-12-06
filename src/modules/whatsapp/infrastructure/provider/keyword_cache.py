"""Django-cache wrappers for the keyword filter.

They live here, not in the framework-free resolver. A failure is never cached:
the wrapped call raises before anything is stored. Like the other caches in this
project, a broken cache backend (e.g. Redis down) behaves as a miss.
"""

import hashlib
import logging
from uuid import UUID

from django.core.cache import cache

from src.modules.whatsapp.application.interfaces.keyword_provider import (
    ConversationKeywordLookup,
    KeywordCatalog,
    KeywordOption,
)

logger = logging.getLogger(__name__)

_MISS = object()


def _get(key: str):
    try:
        return cache.get(key, _MISS)
    except Exception:
        logger.warning("Keyword cache read failed; treated as a miss.")
        return _MISS


def _set(key: str, value, ttl: int) -> None:
    if ttl <= 0:
        return
    try:
        cache.set(key, value, ttl)
    except Exception:
        logger.warning("Keyword cache write failed.")


class CachedConversationKeywordLookup(ConversationKeywordLookup):
    """Caches the resolved ids per (company_id, keyword.lower()).

    Built for ONE company. The list, bulk preview and bulk execute then see the
    same ids for ``ttl`` seconds, so COUNT_CHANGED is not triggered by the
    provider's data drifting between the calls.
    """

    def __init__(self, inner: ConversationKeywordLookup, company_id: UUID, ttl: int):
        self.inner = inner
        self.company_id = company_id
        self.ttl = ttl

    def conversation_ids_for_keyword(
        self, base_url: str, api_key: str, keyword: str
    ) -> frozenset[str]:
        key = self._key(keyword)
        cached = _get(key)
        if cached is not _MISS:
            return frozenset(cached)
        ids = self.inner.conversation_ids_for_keyword(base_url, api_key, keyword)
        _set(key, sorted(ids), self.ttl)
        return ids

    def _key(self, keyword: str) -> str:
        # Hashed: a keyword can hold spaces or any characters a cache key may not.
        digest = hashlib.sha256(keyword.strip().lower().encode("utf-8")).hexdigest()
        return f"whatsapp:keyword-ids:{self.company_id}:{digest}"


class CachedKeywordCatalog(KeywordCatalog):
    """Caches a company's keyword options for ``ttl`` seconds."""

    def __init__(self, inner: KeywordCatalog, ttl: int):
        self.inner = inner
        self.ttl = ttl

    def list_keywords(self, company_id: UUID) -> list[KeywordOption]:
        key = f"whatsapp:keyword-catalog:{company_id}"
        cached = _get(key)
        if cached is not _MISS:
            return list(cached)
        options = self.inner.list_keywords(company_id)
        _set(key, list(options), self.ttl)
        return options
