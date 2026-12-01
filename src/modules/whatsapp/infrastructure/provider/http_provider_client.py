import logging

import requests

from src.modules.whatsapp.application.interfaces.provider_client import (
    ProviderProbe,
    WhatsappProviderClient,
)

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 10
PROBE_PATH = "/api/external/whatsapp-leads/?page=1"
_TOTAL_KEYS = ("total_chats", "total", "count")


class HttpProviderClient(WhatsappProviderClient):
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
