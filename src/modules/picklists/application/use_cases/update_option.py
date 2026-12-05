from collections.abc import Callable
from uuid import UUID

from src.modules.picklists.application.interfaces.picklist_repository import (
    PicklistRepository,
)
from src.modules.picklists.application.interfaces.picklist_usage_gateway import (
    PicklistUsageGateway,
)
from src.modules.picklists.domain.entities.picklist_catalog import get_picklist_field
from src.modules.picklists.domain.entities.picklist_option import (
    PicklistOption,
    normalize_option_color,
    normalize_option_value,
    normalize_requires_due_date,
    normalize_stops_inactivity_alerts,
)
from src.modules.shared.application.interfaces.transaction_manager import (
    TransactionManager,
)

_UNSET = object()


class UpdatePicklistOptionUseCase:
    """Rename an option, change its colour / flags and/or show or hide it."""

    def __init__(
        self,
        picklist_repository: PicklistRepository,
        usage_gateway: PicklistUsageGateway,
        transaction_manager: TransactionManager,
        on_alert_flag_changed: Callable[[str], None] | None = None,
    ):
        self.on_alert_flag_changed = on_alert_flag_changed
        self.picklist_repository = picklist_repository
        self.usage_gateway = usage_gateway
        self.transaction_manager = transaction_manager

    def execute(
        self,
        option_id: UUID,
        value: str | object = _UNSET,
        is_active: bool | object = _UNSET,
        color: str | None | object = _UNSET,
        stops_inactivity_alerts: bool | object = _UNSET,
        requires_due_date: bool | object = _UNSET,
    ) -> PicklistOption:
        option = self.picklist_repository.get_by_id(option_id)
        if option is None:
            raise ValueError("Option not found.")

        definition = get_picklist_field(option.module, option.field)
        old_value = option.value
        flag_changed = False

        if value is not _UNSET:
            new_value = normalize_option_value(value, definition)
            if new_value != old_value:
                clash = self.picklist_repository.find_by_value(
                    option.module, option.field, new_value
                )
                if clash is not None and clash.id != option.id:
                    raise ValueError(
                        f'"{new_value}" already exists for {definition.label}.'
                    )
                option.rename(new_value)

        if color is not _UNSET:
            new_color = normalize_option_color(color)
            if new_color != option.color:
                option.set_color(new_color)

        if stops_inactivity_alerts is not _UNSET:
            new_flag = normalize_stops_inactivity_alerts(
                stops_inactivity_alerts, option.module, option.field
            )
            if new_flag != option.stops_inactivity_alerts:
                option.set_stops_inactivity_alerts(new_flag)
                flag_changed = True

        if requires_due_date is not _UNSET:
            new_requires = normalize_requires_due_date(
                requires_due_date, option.module, option.field
            )
            if new_requires != option.requires_due_date:
                option.set_requires_due_date(new_requires)

        if is_active is not _UNSET:
            if is_active:
                option.activate()
            else:
                option.deactivate()

        def apply() -> PicklistOption:
            saved = self.picklist_repository.save(option)
            if saved.value != old_value:
                # Records store the option's text, so a rename must follow
                # them or they would be left pointing at a value that no
                # longer exists.
                self.usage_gateway.replace_value(
                    option.module, option.field, old_value, saved.value
                )
            return saved

        saved = self.transaction_manager.execute(apply)
        if (
            flag_changed
            and self.on_alert_flag_changed is not None
            and option.module == "leads"
            and option.field == "lead_status"
        ):
            self.on_alert_flag_changed(saved.value)
        return saved
