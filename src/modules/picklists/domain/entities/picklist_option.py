from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID, uuid4

from .picklist_catalog import PICKLIST_COLORS, PicklistField


# Where the "stops inactivity alerts" flag applies; elsewhere it is ignored.
INACTIVITY_MODULE = "leads"
INACTIVITY_FIELD = "lead_status"
# Seeded as flagged (compared case-insensitively).
DEFAULT_STOPPING_STATUSES = ("Junk Lead", "Lost Lead", "Not Qualified", "Closed")


# Where the "requires due date" flag applies; elsewhere it is ignored.
FOLLOW_UP_MODULE = "leads"
FOLLOW_UP_FIELD = "lead_status"


def normalize_requires_due_date(raw: object, module: str, field: str) -> bool:
    """Validate the flag; it is stored as False outside leads / lead_status.

    ``None`` (not sent) means "use the default": a new lead status asks for a
    next due date unless the admin turns that off.
    """
    is_lead_status = (module, field) == (FOLLOW_UP_MODULE, FOLLOW_UP_FIELD)
    if raw is None:
        return is_lead_status
    if not isinstance(raw, bool):
        raise ValueError("requires_due_date must be true or false.")
    return raw if is_lead_status else False


def normalize_stops_inactivity_alerts(raw: object, module: str, field: str) -> bool:
    """Validate the flag; it is stored as False outside leads / lead_status."""
    if raw is None:
        return False
    if not isinstance(raw, bool):
        raise ValueError("stops_inactivity_alerts must be true or false.")
    if (module, field) != (INACTIVITY_MODULE, INACTIVITY_FIELD):
        return False
    return raw


def normalize_option_value(raw: object, definition: PicklistField) -> str:
    """Validate and clean text typed by an admin for an option."""
    if not isinstance(raw, str):
        raise ValueError("Option value must be text.")

    # Collapse runs of whitespace so "Trade   Show" and "Trade Show" match.
    value = " ".join(raw.split())

    if not value:
        raise ValueError("Option value cannot be empty.")
    if len(value) > definition.max_length:
        raise ValueError(
            f"Option value cannot be longer than {definition.max_length} characters."
        )
    if any(ord(char) < 32 for char in value):
        raise ValueError("Option value contains invalid characters.")

    return value


def normalize_option_color(raw: object) -> str:
    """Validate a colour palette key. ``None`` / blank clears the colour."""
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise ValueError("Option colour must be text.")

    color = raw.strip().lower()
    if color and color not in PICKLIST_COLORS:
        raise ValueError("Unknown option colour.")
    return color


@dataclass
class PicklistOption:
    id: UUID
    module: str
    field: str
    value: str
    sort_order: int
    is_active: bool
    is_system: bool
    created_at: datetime
    updated_at: datetime
    color: str = ""
    stops_inactivity_alerts: bool = False
    requires_due_date: bool = False

    @classmethod
    def create(
        cls,
        module: str,
        field: str,
        value: str,
        sort_order: int,
        is_system: bool = False,
        color: str = "",
        stops_inactivity_alerts: bool = False,
        requires_due_date: bool = False,
    ) -> "PicklistOption":
        now = datetime.now(timezone.utc)
        return cls(
            id=uuid4(),
            module=module,
            field=field,
            value=value,
            sort_order=sort_order,
            is_active=True,
            is_system=is_system,
            created_at=now,
            updated_at=now,
            color=color,
            stops_inactivity_alerts=stops_inactivity_alerts,
            requires_due_date=requires_due_date,
        )

    def _ensure_editable(self) -> None:
        if self.is_system:
            raise ValueError(
                f'The "{self.value}" option is built in and cannot be changed.'
            )

    def rename(self, new_value: str) -> None:
        self._ensure_editable()
        self.value = new_value

    def set_color(self, new_color: str) -> None:
        self._ensure_editable()
        self.color = new_color

    def set_stops_inactivity_alerts(self, flag: bool) -> None:
        self._ensure_editable()
        self.stops_inactivity_alerts = flag

    def set_requires_due_date(self, flag: bool) -> None:
        self._ensure_editable()
        self.requires_due_date = flag

    def deactivate(self) -> None:
        self._ensure_editable()
        self.is_active = False

    def activate(self) -> None:
        self.is_active = True

    def ensure_deletable(self) -> None:
        self._ensure_editable()
