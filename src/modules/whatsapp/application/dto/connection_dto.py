from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID


@dataclass
class ConnectionOwnerDTO:
    id: UUID
    name: str
    position: int = 0


@dataclass
class ConnectionDTO:
    """Everything the API may show. There is deliberately no key field, only
    ``has_key``: the key (plain or encrypted) never leaves the use cases."""

    is_enabled: bool
    is_paused: bool
    is_running: bool
    provider_base_url: str
    whatsapp_number: str
    has_key: bool
    lead_source: str
    default_status: str
    assignment_mode: str
    single_owner: ConnectionOwnerDTO | None
    rotation_owners: list[ConnectionOwnerDTO]
    is_configured: bool
    name_prefix: str
    next_lead_number: int
    first_import_confirmed_at: datetime | None
    last_sync_at: datetime | None
    last_sync_status: str
    last_sync_summary: dict = field(default_factory=dict)
    created_at: datetime | None = None
    updated_at: datetime | None = None
