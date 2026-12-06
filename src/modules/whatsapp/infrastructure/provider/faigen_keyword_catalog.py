import logging
from datetime import datetime, timezone as dt_timezone
from uuid import UUID

import requests
from django.conf import settings
from django.utils.dateparse import parse_datetime

from src.modules.whatsapp.application.interfaces.keyword_provider import (
    KeywordCatalog,
    KeywordCatalogNotConfigured,
    KeywordOption,
    KeywordServiceAuthError,
)
from src.modules.whatsapp.application.interfaces.provider_client import ProviderError
from src.modules.whatsapp.infrastructure.provider.faigen_access import (
    company_may_use_keywords,
)

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 10
KEYWORDS_PATH = "/api/v1/conversations/keywords"


class FaigenKeywordCatalog(KeywordCatalog):
    """GET {FAIGEN_API_BASE_URL}/api/v1/conversations/keywords, header x-api-key.

    One global key (FAIGEN_API_KEY). With FAIGEN_COMPANY_ID set, only that
    company gets options: any other company gets [] and the service is not
    called. With it empty any company may use the key, which is only safe while
    the LMS has a single company.

    Messages are fixed strings: neither the key nor the response body is ever
    put in a message or a log line.
    """

    def list_keywords(self, company_id: UUID) -> list[KeywordOption]:
        if not company_may_use_keywords(company_id):
            return []

        api_key = (getattr(settings, "FAIGEN_API_KEY", "") or "").strip()
        base_url = (getattr(settings, "FAIGEN_API_BASE_URL", "") or "").strip()
        if not api_key or not base_url:
            raise KeywordCatalogNotConfigured()

        try:
            response = requests.get(
                base_url.rstrip("/") + KEYWORDS_PATH,
                headers={"x-api-key": api_key, "Accept": "application/json"},
                timeout=TIMEOUT_SECONDS,
                allow_redirects=False,
            )
        except requests.Timeout:
            raise ProviderError("The keyword service did not answer in time.") from None
        except requests.RequestException:
            logger.warning("The keyword service could not be reached.")
            raise ProviderError("Could not reach the keyword service.") from None

        if response.status_code in (401, 403):
            raise KeywordServiceAuthError()
        if response.status_code != 200:
            raise ProviderError(
                f"The keyword service answered with HTTP {response.status_code}."
            )
        try:
            body = response.json()
        except ValueError:
            raise ProviderError("The keyword service answer was not JSON.") from None
        return self._parse(body)

    @classmethod
    def _parse(cls, body) -> list[KeywordOption]:
        if (
            not isinstance(body, dict)
            or body.get("success") is False
            or not isinstance(body.get("data"), list)
        ):
            raise ProviderError(
                "The keyword service answer was not in the expected format."
            )

        options: list[KeywordOption] = []
        seen: set[str] = set()
        for row in body["data"]:
            if not isinstance(row, dict) or row.get("configured") is False:
                continue
            keyword = row.get("keyword")
            if not isinstance(keyword, str) or not keyword.strip():
                continue
            keyword = keyword.strip()
            if keyword.lower() in seen:
                continue
            seen.add(keyword.lower())
            conversations = row.get("conversations")
            options.append(
                KeywordOption(
                    keyword=keyword,
                    conversations=(
                        conversations
                        if isinstance(conversations, int)
                        and not isinstance(conversations, bool)
                        else 0
                    ),
                    last_matched_at=cls._moment(row.get("lastMatchedAt")),
                )
            )
        return options

    @staticmethod
    def _moment(value) -> datetime | None:
        if not isinstance(value, str) or not value.strip():
            return None
        try:
            parsed = parse_datetime(value.strip())
        except ValueError:
            return None
        if parsed is not None and parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt_timezone.utc)
        return parsed
