from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from uuid import UUID

DEFAULT_LEAD_SOURCE = "WhatsApp"
DEFAULT_NAME_PREFIX = "WhatsApp Lead"
LEAD_SOURCE_MAX_LENGTH = 100
NAME_PREFIX_MAX_LENGTH = 60
NUMBER_MAX_LENGTH = 20
BASE_URL_MAX_LENGTH = 255


class AssignmentMode(str, Enum):
    SINGLE_OWNER = "SINGLE_OWNER"
    ROTATION = "ROTATION"


@dataclass
class ConnectionOwner:
    id: UUID
    name: str
    position: int = 0


@dataclass
class WhatsappConnection:
    """A company's WhatsApp provider account and how its chats become leads.

    ``api_key_encrypted`` is the Fernet token; the plain key only exists
    inside the use cases that set or test it and is never kept here.
    """

    company_id: UUID
    id: UUID | None = None
    is_enabled: bool = False
    is_paused: bool = False
    provider_base_url: str = ""
    api_key_encrypted: str = ""
    api_key_fingerprint: str | None = None
    whatsapp_number: str = ""
    lead_source: str = DEFAULT_LEAD_SOURCE
    default_status: str = ""
    assignment_mode: AssignmentMode = AssignmentMode.SINGLE_OWNER
    single_owner: ConnectionOwner | None = None
    rotation_owners: list[ConnectionOwner] = field(default_factory=list)
    last_assigned_position: int | None = None
    name_prefix: str = DEFAULT_NAME_PREFIX
    next_lead_number: int = 1
    first_import_confirmed_at: datetime | None = None
    last_sync_at: datetime | None = None
    last_sync_status: str = ""
    last_sync_summary: dict = field(default_factory=dict)
    sync_started_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @property
    def is_saved(self) -> bool:
        return self.id is not None

    @property
    def has_key(self) -> bool:
        return bool(self.api_key_encrypted)

    @property
    def has_eligible_owner(self) -> bool:
        if self.assignment_mode is AssignmentMode.ROTATION:
            return bool(self.rotation_owners)
        return self.single_owner is not None

    @property
    def is_running(self) -> bool:
        """Enabled by the operator and not paused by the company."""
        return self.is_enabled and not self.is_paused
