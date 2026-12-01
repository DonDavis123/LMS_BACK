import ipaddress
import re
from urllib.parse import urlsplit

from src.modules.picklists.application.interfaces.picklist_repository import (
    PicklistRepository,
)
from src.modules.picklists.application.use_cases.create_option import (
    CreatePicklistOptionUseCase,
)
from src.modules.whatsapp.application.dto.connection_dto import (
    ConnectionDTO,
    ConnectionOwnerDTO,
)
from src.modules.whatsapp.domain.entities.whatsapp_connection import (
    BASE_URL_MAX_LENGTH,
    LEAD_SOURCE_MAX_LENGTH,
    NAME_PREFIX_MAX_LENGTH,
    ConnectionOwner,
    WhatsappConnection,
)

class ConflictError(ValueError):
    """The action clashes with the current state (answered with HTTP 409)."""


NOT_SET_UP = "WhatsApp is not set up for your company yet."
NOT_ENABLED = "WhatsApp is not enabled for your company. Ask your platform administrator."

_NUMBER_RE = re.compile(r"^\+?[0-9]{6,19}$")
_BLOCKED_HOSTS = {"localhost", "localhost.localdomain"}


def _has_control_chars(text: str) -> bool:
    return any(ord(char) < 32 or ord(char) == 127 for char in text)


def normalize_base_url(raw) -> str:
    """http(s) URL without a trailing slash. Blank clears it."""
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise ValueError("provider_base_url must be text.")
    url = raw.strip().rstrip("/")
    if not url:
        return ""
    if len(url) > BASE_URL_MAX_LENGTH or _has_control_chars(url) or " " in url:
        raise ValueError("provider_base_url is not a valid URL.")

    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("provider_base_url must start with http:// or https://.")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("provider_base_url must be a plain address (no login or query).")

    host = parts.hostname.lower()
    blocked = host in _BLOCKED_HOSTS or host.endswith(".localhost")
    try:
        address = ipaddress.ip_address(host)
        blocked = blocked or not address.is_global
    except ValueError:
        pass
    if blocked:
        raise ValueError("provider_base_url must be a public address.")
    return url


def normalize_number(raw) -> str:
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise ValueError("whatsapp_number must be text.")
    number = re.sub(r"[\s\-().]", "", raw)
    if not number:
        return ""
    if not _NUMBER_RE.match(number):
        raise ValueError("whatsapp_number must be a phone number such as +919876543210.")
    return number


def normalize_api_key(raw) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("api_key cannot be empty.")
    key = raw.strip()
    if len(key) < 8 or len(key) > 512 or _has_control_chars(key) or " " in key:
        raise ValueError("api_key is not valid.")
    return key


def normalize_lead_source(raw) -> str:
    if not isinstance(raw, str):
        raise ValueError("lead_source must be text.")
    text = " ".join(raw.split())
    if not text:
        raise ValueError("lead_source cannot be empty.")
    if len(text) > LEAD_SOURCE_MAX_LENGTH or _has_control_chars(text):
        raise ValueError("lead_source is not valid.")
    return text


def normalize_name_prefix(raw) -> str:
    if not isinstance(raw, str):
        raise ValueError("name_prefix must be text.")
    text = " ".join(raw.split())
    if not text:
        raise ValueError("name_prefix cannot be empty.")
    if len(text) > NAME_PREFIX_MAX_LENGTH or _has_control_chars(text):
        raise ValueError(
            f"name_prefix cannot be longer than {NAME_PREFIX_MAX_LENGTH} characters."
        )
    return text


def ensure_lead_source_option(picklist_repository: PicklistRepository, value: str) -> None:
    """Make sure ``value`` is an option of the company's Lead Source picklist.

    Idempotent: an existing option (even a hidden one, which is the admin's
    choice) is left alone.
    """
    module, field = "leads", "lead_source"
    picklist_repository.ensure_defaults(module)
    if picklist_repository.find_by_value(module, field, value) is None:
        CreatePicklistOptionUseCase(picklist_repository).execute(module, field, value)


def _owner_dto(owner: ConnectionOwner | None) -> ConnectionOwnerDTO | None:
    if owner is None:
        return None
    return ConnectionOwnerDTO(id=owner.id, name=owner.name, position=owner.position)


def to_dto(connection: WhatsappConnection) -> ConnectionDTO:
    return ConnectionDTO(
        is_enabled=connection.is_enabled,
        is_paused=connection.is_paused,
        is_running=connection.is_running,
        provider_base_url=connection.provider_base_url,
        whatsapp_number=connection.whatsapp_number,
        has_key=connection.has_key,
        lead_source=connection.lead_source,
        default_status=connection.default_status,
        assignment_mode=connection.assignment_mode.value,
        single_owner=_owner_dto(connection.single_owner),
        rotation_owners=[_owner_dto(owner) for owner in connection.rotation_owners],
        is_configured=connection.has_eligible_owner,
        name_prefix=connection.name_prefix,
        next_lead_number=connection.next_lead_number,
        first_import_confirmed_at=connection.first_import_confirmed_at,
        last_sync_at=connection.last_sync_at,
        last_sync_status=connection.last_sync_status,
        last_sync_summary=connection.last_sync_summary,
        created_at=connection.created_at,
        updated_at=connection.updated_at,
    )
