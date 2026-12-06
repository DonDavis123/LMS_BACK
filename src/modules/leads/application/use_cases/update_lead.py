from datetime import datetime, timedelta, timezone

from src.modules.shared.application.dto.contact_point_match import RECORD_LEAD
from src.modules.shared.application.services.duplicate_guard import DuplicateGuard
from src.modules.leads.application.dto.update_lead import UpdateLeadDTO, _UNSET
from src.modules.leads.application.interfaces.lead_repository import LeadRepository
from src.modules.leads.application.services.lead_task_gate import (
    ensure_tasks_cleared,
    is_closed_status,
)
from src.modules.leads.domain.entities.option_text import option_text
from src.modules.tasks.application.interfaces.task_repository import TaskRepository
from src.modules.picklists.application.interfaces.picklist_repository import PicklistRepository
from src.modules.picklists.application.services.option_validation import (
    option_requires_due_date,
    resolve_option_value,
)
from src.modules.users.application.interfaces.user_repository import UserRepository
from src.modules.users.domain.entities.role import is_owner_role
from src.modules.shared.application.services.restricted_actor import is_restricted_actor
from src.modules.timeline.application.interfaces.timeline_recorder import TimelineRecorder
from src.modules.timeline.application.services.change_tracker import (
    build_field_changes,
    format_field_changes,
    resolve_relationship_changes,
)
from src.modules.shared.application.interfaces.transaction_manager import TransactionManager


class UpdateLeadUseCase:
    def __init__(
        self,
        lead_repository: LeadRepository,
        user_repository: UserRepository,
        timeline_recorder: TimelineRecorder,
        transaction_manager: TransactionManager,
        picklist_repository: PicklistRepository | None = None,
        duplicate_guard: DuplicateGuard | None = None,
        task_repository: TaskRepository | None = None,
    ):
        self.lead_repository = lead_repository
        self.user_repository = user_repository
        self.timeline_recorder = timeline_recorder
        self.transaction_manager = transaction_manager
        # The company's own dropdown options. When given, Lead Source /
        # Status / Industry / Rating must be one of them.
        self.picklist_repository = picklist_repository
        # An email / phone may only belong to one lead, contact or account.
        self.duplicate_guard = duplicate_guard
        # Used to refuse closing a lead that still has unfinished or
        # unverified tasks.
        self.task_repository = task_repository

    def _option(self, field: str, value, current_value):
        value = option_text(value)
        if self.picklist_repository is None:
            return value
        # Keeping the record's current value is always allowed, even if an
        # admin has hidden that option since.
        return resolve_option_value(
            self.picklist_repository, "leads", field, value, current_value=current_value
        )

    def _ensure_due_date_given(self, data: UpdateLeadDTO, existing_lead, chosen: dict) -> None:
        """A status the company marked "requires due date" needs a next due date.

        Applies when the lead moves into that status without a date, and when
        a date is explicitly cleared while the lead stays in it.
        """
        if self.picklist_repository is None:
            return
        new_status = chosen.get("lead_status")
        status_changing = (
            new_status is not None
            and new_status.casefold() != option_text(existing_lead.lead_status).casefold()
        )
        date_missing = data.next_due_date is _UNSET or data.next_due_date is None
        date_cleared = data.next_due_date is None
        if not ((status_changing and date_missing) or date_cleared):
            return
        status = new_status if new_status is not None else existing_lead.lead_status
        if option_requires_due_date(
            self.picklist_repository, "leads", "lead_status", status
        ):
            raise ValueError(
                f'A next due date is required for the "{option_text(status)}" status.'
            )

    def execute(self, data: UpdateLeadDTO, current_user_id=None):
        existing_lead = self.lead_repository.get_by_id(data.lead_id)
        if existing_lead is None:
            raise ValueError("Lead not found.")

        # Once converted, the Lead is a read-only historical record. Any
        # further changes must be made on the Contact / Account it became.
        if existing_lead.is_converted:
            raise ValueError(
                "This lead has been converted and can no longer be edited. "
                "Update the related Contact or Company instead."
            )

        follow_up_given = (
            data.status_note is not _UNSET or data.next_due_date is not _UNSET
        )
        if follow_up_given and data.lead_status is _UNSET:
            raise ValueError(
                "Choose a lead status to add a status note or a next due date."
            )
        now = datetime.now(timezone.utc)
        if (
            data.next_due_date is not _UNSET
            and data.next_due_date is not None
            and data.next_due_date < now - timedelta(minutes=5)
        ):
            raise ValueError("The next due date cannot be in the past.")

        # Checked up front so a bad value fails before anything is changed.
        chosen = {
            field: self._option(field, getattr(data, field), getattr(existing_lead, field))
            for field in ("lead_source", "lead_status", "industry", "rating")
            if getattr(data, field) is not _UNSET
        }

        self._ensure_due_date_given(data, existing_lead, chosen)

        # A lead with unfinished or unverified tasks cannot be closed.
        new_status = chosen.get("lead_status")
        if (
            new_status is not None
            and is_closed_status(new_status)
            and not is_closed_status(existing_lead.lead_status)
        ):
            ensure_tasks_cleared(self.task_repository, existing_lead.id, "closed")

        if self.duplicate_guard is not None:
            self.duplicate_guard.ensure_unique(
                emails=[data.email] if data.email is not _UNSET else [],
                phones=[
                    value
                    for value in (data.phone, data.mobile_number)
                    if value is not _UNSET
                ],
                exclude=(RECORD_LEAD, existing_lead.id),
                previous_emails=[existing_lead.email],
                previous_phones=[existing_lead.phone, existing_lead.mobile_number],
            )

        updateable_fields = (
            "name", "title", "company_name", "email", "mobile_number", "phone",
            "lead_source", "lead_status", "industry", "rating", "website",
            "number_of_employees", "annual_revenue", "owner_id", "address", "city",
            "state", "country", "postal_code", "description",
        )
        old_values = {field: getattr(existing_lead, field) for field in updateable_fields}

        def update():
            if data.name is not _UNSET:
                if data.name != existing_lead.name:
                    # A person chose a real name, so the placeholder is gone.
                    existing_lead.name_pending = False
                existing_lead.name = data.name
            if data.title is not _UNSET:
                existing_lead.title = data.title
            if data.company_name is not _UNSET:
                existing_lead.company_name = data.company_name
            if data.email is not _UNSET:
                existing_lead.email = data.email
            if data.mobile_number is not _UNSET:
                existing_lead.mobile_number = data.mobile_number
            if data.phone is not _UNSET:
                existing_lead.phone = data.phone
            if "lead_source" in chosen:
                existing_lead.lead_source = chosen["lead_source"]
            if "lead_status" in chosen:
                existing_lead.lead_status = chosen["lead_status"]
            if "industry" in chosen:
                existing_lead.industry = chosen["industry"]
            if "rating" in chosen:
                existing_lead.rating = chosen["rating"]
            if data.website is not _UNSET:
                existing_lead.website = data.website
            if data.number_of_employees is not _UNSET:
                existing_lead.number_of_employees = data.number_of_employees
            if data.annual_revenue is not _UNSET:
                existing_lead.annual_revenue = data.annual_revenue

            if data.owner_id is not _UNSET:
                # A Relationship Manager cannot hand a lead to someone else.
                if (
                    data.owner_id != existing_lead.owner_id
                    and is_restricted_actor(self.user_repository, current_user_id)
                ):
                    raise ValueError("You are not allowed to reassign leads.")
                owner = self.user_repository.get_by_id(data.owner_id)
                if owner is None:
                    raise ValueError("Selected owner does not exist.")
                if not owner.is_active:
                    raise ValueError("Selected owner is inactive.")
                if not is_owner_role(owner.role):
                    raise ValueError("Selected owner must be an ADMIN, SUPERADMIN or RELATIONSHIP_MANAGER.")
                existing_lead.owner_id = data.owner_id

            if data.address is not _UNSET:
                existing_lead.address = data.address
            if data.city is not _UNSET:
                existing_lead.city = data.city
            if data.state is not _UNSET:
                existing_lead.state = data.state
            if data.country is not _UNSET:
                existing_lead.country = data.country
            if data.postal_code is not _UNSET:
                existing_lead.postal_code = data.postal_code
            if data.description is not _UNSET:
                existing_lead.description = data.description

            saved = self.lead_repository.save(existing_lead)
            new_values = {field: getattr(saved, field) for field in updateable_fields}
            changes = build_field_changes(old_values, new_values)
            changes = resolve_relationship_changes(
                changes,
                {
                    "owner_id": lambda user_id: (
                        user.name
                        if (user := self.user_repository.get_by_id(user_id))
                        else None
                    ),
                },
            )

            # Note + due date chosen with the status. A new status starts with a
            # clean slate, so an old follow-up never carries over to it.
            status_changed = "lead_status" in changes
            follow_up_changes = {}
            if status_changed or follow_up_given:
                old_note = saved.status_follow_up_note
                old_due = saved.status_follow_up_due_at
                base_note = None if status_changed else old_note
                base_due = None if status_changed else old_due
                note = base_note
                if data.status_note is not _UNSET:
                    note = (data.status_note or "").strip() or None
                due = base_due if data.next_due_date is _UNSET else data.next_due_date
                if (note, due) != (old_note, old_due):
                    self.lead_repository.set_status_follow_up(
                        saved.id,
                        note=note,
                        due_at=due,
                        set_at=now if (note or due) else None,
                    )
                    if note != old_note:
                        follow_up_changes["status_note"] = {
                            "old_value": old_note, "new_value": note,
                        }
                    if due != old_due:
                        follow_up_changes["next_due_date"] = {
                            "old_value": old_due.isoformat() if old_due else None,
                            "new_value": due.isoformat() if due else None,
                        }
            follow_up_metadata = {}
            if status_changed:
                if note:
                    follow_up_metadata["status_note"] = note
                if due:
                    follow_up_metadata["next_due_date"] = due.isoformat()

            if not changes and follow_up_changes:
                # Same status, only its note / due date was edited.
                self.timeline_recorder.record(
                    event_type="LEAD_UPDATED",
                    actor_id=current_user_id or saved.owner_id,
                    message=f"Follow-up for lead {saved.name} was updated.",
                    metadata={"changes": follow_up_changes},
                    targets=[("LEAD", saved.id)],
                )

            if changes:
                if set(changes) == {"lead_status"}:
                    event_type = "LEAD_STATUS_CHANGED"
                    message = (
                        f"Lead status changed from "
                        f"{changes['lead_status']['old_value']} to "
                        f"{changes['lead_status']['new_value']}."
                    )
                else:
                    event_type = "LEAD_UPDATED"
                    change_summary = format_field_changes(
                        changes,
                        field_labels={
                            "name": "Name",
                            "title": "Title",
                            "company_name": "Company Name",
                            "email": "Email",
                            "mobile_number": "Mobile Number",
                            "phone": "Phone",
                            "lead_source": "Lead Source",
                            "lead_status": "Lead Status",
                            "industry": "Industry",
                            "rating": "Rating",
                            "website": "Website",
                            "number_of_employees": "Number of Employees",
                            "annual_revenue": "Annual Revenue",
                            "owner_id": "Owner",
                            "address": "Address",
                            "city": "City",
                            "state": "State",
                            "country": "Country",
                            "postal_code": "Postal Code",
                            "description": "Description",
                        },
                    )
                    message = (
                        f"Lead {saved.name} was updated. "
                        f"Changes: {change_summary}"
                    )

                self.timeline_recorder.record(
                    event_type=event_type,
                    actor_id=current_user_id or saved.owner_id,
                    message=message,
                    metadata={"changes": changes, **follow_up_metadata},
                    targets=[("LEAD", saved.id)],
                )

            return saved

        return self.transaction_manager.execute(update)
