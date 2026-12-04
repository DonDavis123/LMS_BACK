from datetime import datetime, timezone

from src.modules.leads.application.dto.lead_alert_settings import LeadAlertSettings
from src.modules.leads.application.interfaces.lead_alert_settings_repository import (
    LeadAlertSettingsRepository,
)
from src.modules.leads.application.interfaces.lead_attention_repository import (
    LeadAttentionRepository,
)
from src.modules.shared.application.interfaces.transaction_manager import (
    TransactionManager,
)

_UNSET = object()


class GetLeadAlertSettingsUseCase:
    def __init__(self, settings_repository: LeadAlertSettingsRepository):
        self.settings_repository = settings_repository

    def execute(self) -> LeadAlertSettings:
        return self.settings_repository.get()


def _int_in_range(value, label: str, low: int, high: int) -> int:
    # bool is an int subclass and floats would silently truncate: reject both.
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label} must be a whole number.")
    if value < low or value > high:
        raise ValueError(f"{label} must be between {low} and {high}.")
    return value


class UpdateLeadAlertSettingsUseCase:
    def __init__(
        self,
        settings_repository: LeadAlertSettingsRepository,
        attention_repository: LeadAttentionRepository,
        transaction_manager: TransactionManager,
    ):
        self.settings_repository = settings_repository
        self.attention_repository = attention_repository
        self.transaction_manager = transaction_manager

    def execute(
        self,
        no_action_hours=_UNSET,
        stale_days=_UNSET,
        now: datetime | None = None,
    ) -> LeadAlertSettings:
        current = self.settings_repository.get()
        new_hours = (
            current.no_action_hours
            if no_action_hours is _UNSET
            else _int_in_range(no_action_hours, "no_action_hours", 1, 720)
        )
        if stale_days is _UNSET:
            new_stale = current.stale_days
        elif stale_days is None:
            new_stale = None
        else:
            new_stale = _int_in_range(stale_days, "stale_days", 1, 365)

        updated = LeadAlertSettings(no_action_hours=new_hours, stale_days=new_stale)
        if updated == current:
            return current

        def apply() -> LeadAlertSettings:
            self.settings_repository.save(updated)
            ids = self.attention_repository.recompute_all()
            # A shorter timer must not fire a flood of alerts at once.
            self.attention_repository.mark_overdue_as_notified(
                now or datetime.now(timezone.utc), ids
            )
            return updated

        return self.transaction_manager.execute(apply)
