import logging
import time
from datetime import datetime, timezone as dt_timezone

import requests
from django.utils.dateparse import parse_datetime

from src.modules.whatsapp.application.interfaces.keyword_provider import (
    ConversationKeywordLookup,
)
from src.modules.whatsapp.application.interfaces.provider_client import (
    ProviderAuthError,
    ProviderChat,
    ProviderError,
    ProviderPage,
    ProviderProbe,
    WhatsappProviderClient,
)

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 10
PROBE_PATH = "/api/external/whatsapp-leads/?page=1"
_TOTAL_KEYS = ("total_chats", "total", "count")

LIST_PATH = "/api/external/whatsapp-leads/"
SYNC_PATH = "/api/external/whatsapp-leads/sync/"
SYNC_TIMEOUT = (5, 20)  # (connect, read) seconds
RETRY_DELAYS = (1, 3)  # seconds before retry 1 and retry 2
MAX_KEYWORD_PAGES = 100  # pages walked for one keyword


class HttpProviderClient(WhatsappProviderClient, ConversationKeywordLookup):
    """GET {base}/api/external/whatsapp-leads/?page=1 with header x-api-key.

    Messages are fixed strings: neither the key nor the provider's response
    body is ever put in a message or a log line.
    """

    def probe(self, base_url: str, api_key: str) -> ProviderProbe:
        url = base_url.rstrip("/") + PROBE_PATH
        try:
            response = requests.get(
                url,
                headers={"x-api-key": api_key, "Accept": "application/json"},
                timeout=TIMEOUT_SECONDS,
                allow_redirects=False,
            )
        except requests.Timeout:
            return ProviderProbe(False, None, "The provider did not answer in time.")
        except requests.RequestException:
            logger.warning("WhatsApp provider probe failed to connect.")
            return ProviderProbe(False, None, "Could not reach the provider.")

        if response.status_code in (401, 403):
            return ProviderProbe(False, None, "The provider rejected the API key.")
        if response.status_code != 200:
            return ProviderProbe(
                False,
                None,
                f"The provider answered with HTTP {response.status_code}.",
            )

        try:
            body = response.json()
        except ValueError:
            return ProviderProbe(False, None, "The provider answer was not JSON.")

        return ProviderProbe(True, self._total(body), "Connection works.")

    # ------------------------------------------------------- sync (Part 2)

    def fetch_page(self, base_url: str, api_key: str, page: int) -> ProviderPage:
        response = self._request(
            "GET", base_url.rstrip("/") + LIST_PATH, api_key, params={"page": page}
        )
        try:
            body = response.json()
        except ValueError:
            raise ProviderError("The provider answer was not JSON.") from None
        return self._parse_page(body, page)

    def trigger_sync(self, base_url: str, api_key: str) -> None:
        self._request("POST", base_url.rstrip("/") + SYNC_PATH, api_key)

    # ------------------------------------------------------- keyword filter

    def conversation_ids_for_keyword(
        self, base_url: str, api_key: str, keyword: str
    ) -> frozenset[str]:
        """Every conversation id the provider lists under ``keyword``.

        Never a partial set: a bulk "select all matching" would silently miss
        chats. Beyond MAX_KEYWORD_PAGES pages it raises instead.
        """
        wanted = keyword.strip().lower()
        url = base_url.rstrip("/") + LIST_PATH
        ids: set[str] = set()
        for number in range(1, MAX_KEYWORD_PAGES + 1):
            response = self._request(
                "GET", url, api_key, params={"keyword": keyword, "page": number}
            )
            try:
                body = response.json()
            except ValueError:
                raise ProviderError("The provider answer was not JSON.") from None
            # Checks the shape and reads the pagination; the rows come from the
            # raw body because ProviderChat does not carry "keywords".
            page = self._parse_page(body, number)
            for row in body["data"]:
                conversation_id = self._keyword_row_id(row, wanted)
                if conversation_id:
                    ids.add(conversation_id)
            if number >= page.pages:
                return frozenset(ids)
        raise ProviderError("The provider has too many results for this keyword.")

    @classmethod
    def _keyword_row_id(cls, row, wanted: str) -> str:
        """The row's conversation_id, or "" when it is invalid (same rules as
        _parse_page) or does not carry the keyword.

        A provider that ignores ?keyword= returns every chat; each row's
        "keywords" list then tells them apart. A row without that list is kept.
        """
        if not isinstance(row, dict):
            return ""
        conversation_id = cls._text(row.get("conversation_id"))
        if not conversation_id or not cls._text(row.get("phone_full")):
            return ""
        keywords = row.get("keywords")
        if isinstance(keywords, list):
            carried = {
                item.strip().lower() for item in keywords if isinstance(item, str)
            }
            if wanted not in carried:
                return ""
        return conversation_id

    @staticmethod
    def _request(method: str, url: str, api_key: str, params=None):
        """One call with 2 retries (1 s, then 3 s) on timeouts and 5xx only.

        Auth failures are never retried. Nothing raised or logged here
        contains the key or the response body.
        """
        attempts = len(RETRY_DELAYS) + 1
        for attempt in range(attempts):
            last = attempt == attempts - 1
            try:
                response = requests.request(
                    method,
                    url,
                    params=params,
                    headers={"x-api-key": api_key, "Accept": "application/json"},
                    timeout=SYNC_TIMEOUT,
                    allow_redirects=False,
                )
            except (requests.Timeout, requests.ConnectionError):
                if last:
                    raise ProviderError("Could not reach the provider.") from None
                time.sleep(RETRY_DELAYS[attempt])
                continue
            except requests.RequestException:
                raise ProviderError("Could not reach the provider.") from None

            status = response.status_code
            if status in (401, 403):
                raise ProviderAuthError()
            if 500 <= status < 600:
                if last:
                    raise ProviderError(f"The provider answered with HTTP {status}.")
                time.sleep(RETRY_DELAYS[attempt])
                continue
            if not 200 <= status < 300:
                raise ProviderError(f"The provider answered with HTTP {status}.")
            return response
        raise ProviderError()  # pragma: no cover - the loop always returns/raises

    @classmethod
    def _parse_page(cls, body, requested_page: int) -> ProviderPage:
        if not isinstance(body, dict) or not isinstance(body.get("data"), list):
            raise ProviderError("The provider answer was not in the expected format.")

        chats: list[ProviderChat] = []
        invalid = 0
        for row in body["data"]:
            if not isinstance(row, dict):
                invalid += 1
                continue
            conversation_id = cls._text(row.get("conversation_id"))
            phone_full = cls._text(row.get("phone_full"))
            if not conversation_id or not phone_full:
                invalid += 1
                continue
            chats.append(
                ProviderChat(
                    conversation_id=conversation_id,
                    phone_full=phone_full,
                    first_message=cls._text(row.get("first_message")),
                    first_message_at=cls._moment(row.get("first_message_at")),
                    last_message=cls._text(row.get("last_message")),
                    last_message_at=cls._moment(row.get("last_message_at")),
                )
            )

        pagination = body.get("pagination")
        pagination = pagination if isinstance(pagination, dict) else {}
        return ProviderPage(
            chats=chats,
            invalid_rows=invalid,
            total=cls._number(pagination.get("total"), len(chats) + invalid),
            page=cls._number(pagination.get("page"), requested_page),
            pages=cls._number(pagination.get("pages"), requested_page),
        )

    @staticmethod
    def _text(value) -> str:
        if value is None or isinstance(value, bool):
            return ""
        return str(value).strip() if not isinstance(value, str) else value.strip()

    @staticmethod
    def _number(value, default: int) -> int:
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
        return default

    @staticmethod
    def _moment(value) -> datetime | None:
        """UTC ISO string -> aware datetime (naive values are taken as UTC)."""
        if not isinstance(value, str) or not value.strip():
            return None
        try:
            parsed = parse_datetime(value.strip())
        except ValueError:
            return None
        if parsed is None:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt_timezone.utc)
        return parsed

    @staticmethod
    def _total(body) -> int | None:
        if not isinstance(body, dict):
            return len(body) if isinstance(body, list) else None
        for key in _TOTAL_KEYS:
            value = body.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                return value
        for key in ("results", "data", "chats"):
            if isinstance(body.get(key), list):
                return len(body[key])
        return None
