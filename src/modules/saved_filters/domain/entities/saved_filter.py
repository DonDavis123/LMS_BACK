import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone

# One screen / feature of the app, e.g. "leads", "contacts", "whatsapp_inbox".
# Free-form on purpose: a new screen can start saving its filters without a
# backend change.
SCOPE_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,49}$")

# Filters are small UI state (a few dropdowns, a search text, a date range).
MAX_FILTERS_BYTES = 8 * 1024
# Upper bound of screens one user can save filters for.
MAX_SCOPES_PER_USER = 50


def normalize_scope(raw: object) -> str:
    """Validate the screen key the filters belong to."""
    if not isinstance(raw, str):
        raise ValueError("Filter scope must be text.")

    scope = raw.strip().lower()
    if not SCOPE_PATTERN.match(scope):
        raise ValueError(
            "Filter scope must be 1-50 characters: letters, digits, '_' or '-'."
        )
    return scope


def normalize_filters(raw: object) -> dict:
    """Validate the filter values sent by the screen (a JSON object)."""
    if not isinstance(raw, dict):
        raise ValueError("Filters must be an object.")

    try:
        encoded = json.dumps(raw, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError):
        raise ValueError("Filters must be valid JSON.") from None

    if len(encoded.encode("utf-8")) > MAX_FILTERS_BYTES:
        raise ValueError("Saved filters are too large.")

    return raw


@dataclass
class SavedFilter:
    scope: str
    filters: dict
    updated_at: datetime

    @classmethod
    def create(cls, scope: str, filters: dict) -> "SavedFilter":
        return cls(
            scope=normalize_scope(scope),
            filters=normalize_filters(filters),
            updated_at=datetime.now(timezone.utc),
        )
