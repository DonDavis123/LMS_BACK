from dataclasses import dataclass


@dataclass(frozen=True)
class LeadAlertSettings:
    no_action_hours: int
    stale_days: int | None
