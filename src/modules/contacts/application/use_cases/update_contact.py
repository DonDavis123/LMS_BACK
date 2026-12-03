from datetime import datetime, timezone
from uuid import UUID

from src.modules.accounts.application.interfaces.account_repository import AccountRepository
from src.modules.contacts.application.dto.update_contact import UpdateContactDTO
from src.modules.contacts.application.interfaces.contact_repository import ContactRepository
from src.modules.picklists.application.interfaces.picklist_repository import PicklistRepository
from src.modules.picklists.application.services.option_validation import resolve_option_value
from src.modules.shared.application.dto.contact_point_match import RECORD_CONTACT
from src.modules.shared.application.services.duplicate_guard import DuplicateGuard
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


class UpdateContactUseCase:
    def __init__(
        self,
        contact_repository: ContactRepository,
        account_repository: AccountRepository,
        user_repository: UserRepository,
        timeline_recorder: TimelineRecorder,
        transaction_manager: TransactionManager,
        picklist_repository: PicklistRepository | None = None,
        duplicate_guard: DuplicateGuard | None = None,
    ):
        self.contact_repository = contact_repository
        self.account_repository = account_repository
        self.user_repository = user_repository
        self.timeline_recorder = timeline_recorder
        self.transaction_manager = transaction_manager
        # The company's own dropdown options. When given, Lead Source must
        # be one of them.
        self.picklist_repository = picklist_repository
        # An email / phone may only belong to one lead, contact or account.
        self.duplicate_guard = duplicate_guard

    def _option(self, field: str, value, current_value):
        if self.picklist_repository is None:
            return value
        # Keeping the record's current value is always allowed, even if an
        # admin has hidden that option since.
        return resolve_option_value(
            self.picklist_repository, "contacts", field, value, current_value=current_value
        )

    def execute(self, data: UpdateContactDTO, current_user_id: UUID):
        contact = self.contact_repository.get_by_id(data.contact_id)
        if contact is None:
            raise ValueError("Contact not found.")

        fields = dict(data.fields)

        # Checked up front so a bad dropdown value fails before anything changes.
        if "lead_source" in fields:
            fields["lead_source"] = self._option(
                "lead_source", fields["lead_source"], contact.lead_source
            )

        email_fields = ("email", "secondary_email")
        phone_fields = ("phone", "mobile", "other_phone", "home_phone")
        if self.duplicate_guard is not None:
            self.duplicate_guard.ensure_unique(
                emails=[fields[f] for f in email_fields if f in fields],
                phones=[fields[f] for f in phone_fields if f in fields],
                exclude=(RECORD_CONTACT, contact.id),
                previous_emails=[getattr(contact, f) for f in email_fields],
                previous_phones=[getattr(contact, f) for f in phone_fields],
            )

        updateable_fields = (
            "account_id", "contact_owner_id", "name", "email", "secondary_email",
            "phone", "other_phone", "mobile", "home_phone", "assistant_phone", "title",
            "department", "lead_source", "vendor_name", "date_of_birth", "assistant",
            "email_opt_out", "reporting_to_id", "mailing_address", "mailing_city",
            "mailing_state", "mailing_country", "mailing_postal_code", "other_address",
            "description",
        )
        old_values = {field: getattr(contact, field) for field in updateable_fields}

        def update():
            if "account_id" in fields:
                account_id = fields["account_id"]
                if account_id is not None:
                    account = self.account_repository.get_by_id(account_id)
                    if account is None:
                        raise ValueError("Selected Company not found.")
                    if account.is_deleted:
                        raise ValueError("Cannot assign Contact to a deleted Company.")
                contact.account_id = account_id

            if "contact_owner_id" in fields:
                contact_owner_id = fields["contact_owner_id"]
                if contact_owner_id is None:
                    raise ValueError("Contact owner cannot be null.")
                # A Relationship Manager cannot hand a contact to someone else.
                if (
                    contact_owner_id != contact.contact_owner_id
                    and is_restricted_actor(self.user_repository, current_user_id)
                ):
                    raise ValueError("You are not allowed to reassign contacts.")
                owner = self.user_repository.get_by_id(contact_owner_id)
                if owner is None:
                    raise ValueError("Contact owner does not exist.")
                if not owner.is_active:
                    raise ValueError("Contact owner is inactive.")
                if not is_owner_role(owner.role):
                    raise ValueError("Contact owner must be an ADMIN, SUPERADMIN or RELATIONSHIP_MANAGER.")
                contact.contact_owner_id = contact_owner_id

            for field in updateable_fields:
                if field in {"account_id", "contact_owner_id"}:
                    continue
                if field in fields:
                    setattr(contact, field, fields[field])

            contact.modified_by_id = current_user_id
            contact.updated_at = datetime.now(timezone.utc)
            saved = self.contact_repository.save(contact)
            new_values = {field: getattr(saved, field) for field in updateable_fields}
            changes = build_field_changes(old_values, new_values)
            changes = resolve_relationship_changes(
                changes,
                {
                    "account_id": lambda account_id: (
                        account.account_name
                        if (account := self.account_repository.get_by_id(account_id))
                        else None
                    ),
                    "contact_owner_id": lambda user_id: (
                        user.name
                        if (user := self.user_repository.get_by_id(user_id))
                        else None
                    ),
                    "reporting_to_id": lambda contact_id: (
                        contact.name
                        if (contact := self.contact_repository.get_by_id(contact_id))
                        else None
                    ),
                },
            )

            if changes:
                change_summary = format_field_changes(
                    changes,
                    field_labels={
                        "account_id": "Company",
                        "contact_owner_id": "Contact Owner",
                        "name": "Name",
                        "email": "Email",
                        "secondary_email": "Secondary Email",
                        "phone": "Phone",
                        "other_phone": "Other Phone",
                        "mobile": "Mobile",
                        "home_phone": "Home Phone",
                        "assistant_phone": "Assistant Phone",
                        "title": "Title",
                        "department": "Department",
                        "lead_source": "Lead Source",
                        "vendor_name": "Vendor Name",
                        "date_of_birth": "Date of Birth",
                        "assistant": "Assistant",
                        "email_opt_out": "Email Opt Out",
                        "reporting_to_id": "Reporting To",
                        "mailing_address": "Mailing Address",
                        "mailing_city": "Mailing City",
                        "mailing_state": "Mailing State",
                        "mailing_country": "Mailing Country",
                        "mailing_postal_code": "Mailing Postal Code",
                        "other_address": "Other Address",
                        "description": "Description",
                    },
                )
                targets = [("CONTACT", saved.id)]
                if saved.account_id:
                    targets.append(("ACCOUNT", saved.account_id))
                self.timeline_recorder.record(
                    event_type="CONTACT_UPDATED",
                    actor_id=current_user_id,
                    message=(
                        f"Contact {saved.name} was updated. "
                        f"Changes: {change_summary}"
                    ),
                    metadata={"changes": changes},
                    targets=targets,
                )
            return saved

        return self.transaction_manager.execute(update)
