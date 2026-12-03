from uuid import UUID

from src.modules.contacts.application.interfaces.contact_repository import ContactRepository
from src.modules.leads.application.interfaces.lead_repository import LeadRepository
from src.modules.meetings.application.dto.participant_group import ParticipantGroup
from src.modules.meetings.application.dto.related_group import RelatedGroup
from src.modules.reminders.application.services.reminder_sync_service import ReminderSyncService
from src.modules.meetings.application.dto.update_meeting import UpdateMeetingDTO, _UNSET
from src.modules.meetings.application.interfaces.meeting_repository import MeetingRepository
from src.modules.meetings.application.services.meeting_conference_service import MeetingConferenceService
from src.modules.meetings.application.services.meeting_notification_service import (
    MeetingNotificationService,
)
from src.modules.meetings.application.services.related_validation import validate_related_groups
from src.modules.meetings.domain.entities.meeting import (
    MAX_REMINDER_SUBJECT_LENGTH,
    normalize_reminder_offsets,
)
from src.modules.meetings.domain.enums.meeting_participant_type import MeetingParticipantType
from src.modules.meetings.domain.enums.meeting_related_record_type import MeetingRelatedRecordType
from src.modules.shared.application.interfaces.transaction_manager import TransactionManager
from src.modules.timeline.application.interfaces.timeline_recorder import TimelineRecorder
from src.modules.timeline.application.services.change_tracker import (
    build_field_changes,
    format_field_changes,
    resolve_relationship_changes,
)
from src.modules.shared.application.services.restricted_actor import is_restricted_actor
from src.modules.users.application.interfaces.user_repository import UserRepository


class UpdateMeetingUseCase:
    def __init__(
        self,
        meeting_repository: MeetingRepository,
        user_repository: UserRepository,
        lead_repository: LeadRepository,
        contact_repository: ContactRepository,
        timeline_recorder: TimelineRecorder,
        transaction_manager: TransactionManager,
        reminder_sync_service: ReminderSyncService | None = None,
        conference_service: MeetingConferenceService | None = None,
        notification_service: MeetingNotificationService | None = None,
    ):
        self.meeting_repository = meeting_repository
        self.user_repository = user_repository
        self.lead_repository = lead_repository
        self.contact_repository = contact_repository
        self.timeline_recorder = timeline_recorder
        self.transaction_manager = transaction_manager
        self.reminder_sync_service = reminder_sync_service
        self.conference_service = conference_service
        self.notification_service = notification_service

    def execute(self, data: UpdateMeetingDTO, current_user_id: UUID | None = None):
        meeting = self.meeting_repository.get_by_id(data.meeting_id)
        if meeting is None:
            raise ValueError("Meeting not found.")
        if meeting.is_deleted:
            raise ValueError("Deleted Meeting cannot be updated.")

        fields = data.fields
        allowed = {
            "title", "description", "location", "is_all_day", "start_at", "end_at",
            "host_id", "reminder_at", "send_email_notifications",
            "reminder_offsets", "reminder_subject", "reminder_message",
        }
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"Unsupported Meeting fields: {', '.join(sorted(unknown))}.")

        if "host_id" in fields:
            # A Relationship Manager cannot hand a meeting to another host.
            if fields["host_id"] != meeting.host_id and is_restricted_actor(
                self.user_repository, current_user_id
            ):
                raise ValueError("You are not allowed to change the meeting host.")
            self._validate_user(fields["host_id"], "Meeting host")

        fields = dict(fields)
        if "reminder_offsets" in fields:
            fields["reminder_offsets"] = normalize_reminder_offsets(fields["reminder_offsets"])
        for text_field in ("reminder_subject", "reminder_message"):
            if text_field in fields:
                fields[text_field] = (fields[text_field] or "").strip() or None
        if (fields.get("reminder_subject") or "") and len(fields["reminder_subject"]) > MAX_REMINDER_SUBJECT_LENGTH:
            raise ValueError("Reminder subject is too long.")

        if meeting.external_event_id and fields.get("is_all_day"):
            raise ValueError("A meeting with Google Meet cannot be changed to an all-day meeting.")

        related_changed = data.related_groups is not _UNSET
        related_groups: tuple[RelatedGroup, ...] = ()
        if related_changed:
            related_groups = tuple(data.related_groups)
            self._validate_related(related_groups)

        participants_changed = data.participant_groups is not _UNSET
        participant_groups = () if data.participant_groups is _UNSET else tuple(data.participant_groups)
        if participants_changed:
            self._validate_participants(participant_groups)

        existing_detail = self.meeting_repository.get_by_id_with_details(meeting.id)
        if existing_detail is None:
            raise ValueError("Meeting not found.")

        updateable_fields = (
            "title",
            "description",
            "location",
            "is_all_day",
            "start_at",
            "end_at",
            "host_id",
            "reminder_at",
            "reminder_offsets",
        )
        old_values = {field: getattr(meeting, field) for field in updateable_fields}
        was_notifying = meeting.send_email_notifications
        participants_actually_changed = False

        # Who already hears about the meeting, before anything changes.
        previous_recipients: frozenset[str] = frozenset()
        if self.notification_service is not None and was_notifying:
            previous_recipients = self.notification_service.recipient_snapshot(
                meeting, current_user_id
            )

        def update():
            for field, value in fields.items():
                setattr(meeting, field, value)

            if not meeting.title or not meeting.title.strip():
                raise ValueError("Meeting title cannot be empty.")
            if meeting.end_at < meeting.start_at:
                raise ValueError("Meeting end time cannot be earlier than start time.")

            saved = self.meeting_repository.save(meeting)

            if self.reminder_sync_service is not None:
                # See UpdateTaskUseCase: do not re-create a consumed reminder
                # unless the reminder time actually changed.
                self.reminder_sync_service.sync_meeting(
                    saved,
                    create_if_missing=(
                        old_values["reminder_at"] != saved.reminder_at
                    ),
                )

            if related_changed or participants_changed:
                current_related_groups = related_groups
                if not related_changed:
                    # Participants changed on their own: keep Related To as it is.
                    grouped_related: dict[MeetingRelatedRecordType, list[UUID]] = {}
                    for item in existing_detail.related_to:
                        grouped_related.setdefault(item.record_type, []).append(item.id)
                    current_related_groups = tuple(
                        RelatedGroup(record_type=record_type, record_ids=tuple(ids))
                        for record_type, ids in grouped_related.items()
                    )

                current_participants = participant_groups
                if not participants_changed:
                    grouped: dict[MeetingParticipantType, list[UUID]] = {}
                    for participant in existing_detail.participants:
                        grouped.setdefault(participant.participant_type, []).append(participant.id)
                    current_participants = tuple(
                        ParticipantGroup(
                            participant_type=participant_type,
                            participant_ids=tuple(ids),
                        )
                        for participant_type, ids in grouped.items()
                    )

                self.meeting_repository.replace_relationships(
                    meeting.id,
                    current_related_groups,
                    current_participants,
                )

            saved = self.meeting_repository.get_by_id(meeting.id)
            if saved is None:
                raise ValueError("Meeting not found after update.")

            new_values = {field: getattr(saved, field) for field in updateable_fields}
            changes = build_field_changes(old_values, new_values)
            changes = resolve_relationship_changes(
                changes,
                {
                    "host_id": lambda user_id: (
                        user.name
                        if (user := self.user_repository.get_by_id(user_id))
                        else None
                    ),
                },
            )

            updated_detail = self.meeting_repository.get_by_id_with_details(meeting.id)
            if updated_detail is None:
                raise ValueError("Meeting details could not be loaded after update.")

            relationship_changes = self._relationship_changes(
                existing_detail,
                updated_detail,
            )
            nonlocal participants_actually_changed
            participants_actually_changed = bool(
                relationship_changes and "participants" in relationship_changes
            )
            if relationship_changes:
                changes["relationships"] = relationship_changes

            if changes:
                change_summary_parts = []
                field_changes = {
                    key: value
                    for key, value in changes.items()
                    if key != "relationships"
                }
                if field_changes:
                    change_summary_parts.append(
                        format_field_changes(
                            field_changes,
                            field_labels={
                                "title": "Title",
                                "description": "Description",
                                "location": "Location",
                                "is_all_day": "All Day",
                                "start_at": "Start Time",
                                "end_at": "End Time",
                                "host_id": "Host",
                                "reminder_at": "Reminder",
                                "reminder_offsets": "Reminders",
                            },
                        )
                    )
                if relationship_changes:
                    change_summary_parts.append(self._format_relationship_changes(relationship_changes))

                self.timeline_recorder.record(
                    event_type="MEETING_UPDATED",
                    actor_id=current_user_id or saved.created_by_id,
                    message=(
                        f"Meeting {saved.title} was updated. "
                        f"Changes: {'; '.join(part for part in change_summary_parts if part)}"
                    ),
                    metadata={
                        "meeting_id": str(saved.id),
                        "title": saved.title,
                        "changes": changes,
                    },
                    targets=self._timeline_targets(updated_detail),
                )

            return saved

        saved = self.transaction_manager.execute(update)

        event_fields = ("title", "description", "location", "start_at", "end_at", "host_id")
        event_changed = any(
            old_values[field] != getattr(saved, field) for field in event_fields
        )

        if self.conference_service is not None and saved.external_event_id:
            turned_on = saved.send_email_notifications and not was_notifying
            reminders_changed = old_values["reminder_offsets"] != saved.reminder_offsets
            if event_changed or participants_actually_changed or turned_on or reminders_changed:
                # After the commit; the provider emails the attendees the update
                # (switching email on sends them the invite they never got).
                saved = self.conference_service.sync(saved)

        if self.notification_service is not None:
            # Emails for meetings without a Google event (or just switched on)
            # and the list of people who could not be emailed. Never raises.
            saved = self.notification_service.on_updated(
                saved,
                acting_user_id=current_user_id,
                was_notifying=was_notifying,
                event_changed=event_changed or participants_actually_changed,
                previous_recipients=previous_recipients,
            )

        return saved

    @staticmethod
    def _timeline_targets(detail) -> list[tuple[str, UUID]]:
        targets = [("MEETING", detail.meeting.id)]
        seen = {("MEETING", detail.meeting.id)}
        for related in detail.related_to:
            target = (related.record_type.value, related.id)
            if target not in seen:
                targets.append(target)
                seen.add(target)
        return targets

    @staticmethod
    def _relationship_snapshot(detail) -> dict:
        return {
            # Sorted: rows get new ids on every save, so database order alone
            # would report a change when the selection is identical.
            "related_to": sorted(
                (
                    {
                        "type": item.record_type.value,
                        "id": str(item.id),
                        "name": item.name,
                    }
                    for item in detail.related_to
                ),
                key=lambda entry: (entry["type"], entry["id"]),
            ),
            "participants": sorted(
                (
                    {
                        "type": item.participant_type.value,
                        "id": str(item.id),
                        "name": item.name,
                    }
                    for item in detail.participants
                ),
                key=lambda entry: (entry["type"], entry["id"]),
            ),
        }

    def _relationship_changes(self, old_detail, new_detail) -> dict | None:
        old_snapshot = self._relationship_snapshot(old_detail)
        new_snapshot = self._relationship_snapshot(new_detail)
        changes = {}
        for field in ("related_to", "participants"):
            if old_snapshot[field] != new_snapshot[field]:
                changes[field] = {
                    "old_value": old_snapshot[field],
                    "new_value": new_snapshot[field],
                }
        return changes or None

    @staticmethod
    def _format_relationship_changes(changes: dict) -> str:
        parts = []
        for field, change in changes.items():
            label = "Related To" if field == "related_to" else "Participants"
            old_value = change["old_value"]
            new_value = change["new_value"]
            old_display = ", ".join(
                f"{item['type']}: {item['name']}" for item in old_value
            ) or "None"
            new_display = ", ".join(
                f"{item['type']}: {item['name']}" for item in new_value
            ) or "None"
            parts.append(f"{label}: {old_display} → {new_display}")
        return "; ".join(parts)

    def _validate_user(self, user_id: UUID, label: str) -> None:
        user = self.user_repository.get_by_id(user_id)
        if user is None or not user.is_active:
            raise ValueError(f"{label} does not exist or is inactive.")

    def _validate_related(self, groups: tuple[RelatedGroup, ...]) -> None:
        validate_related_groups(groups, self.lead_repository, self.contact_repository)

    def _validate_participants(self, groups):
        seen: set[UUID] = set()
        for group in groups:
            if len(group.participant_ids) != len(set(group.participant_ids)):
                raise ValueError("Duplicate participants are not allowed.")
            for participant_id in group.participant_ids:
                if participant_id in seen:
                    raise ValueError("The same participant cannot be added more than once.")
                seen.add(participant_id)
                if group.participant_type == MeetingParticipantType.LEAD:
                    item = self.lead_repository.get_by_id(participant_id)
                    if item is None or item.is_deleted:
                        raise ValueError("Selected lead participant not found or is deleted.")
                elif group.participant_type == MeetingParticipantType.CONTACT:
                    item = self.contact_repository.get_by_id(participant_id)
                    if item is None or item.is_deleted:
                        raise ValueError("Selected contact participant not found or is deleted.")
                elif group.participant_type == MeetingParticipantType.USER:
                    self._validate_user(participant_id, "Selected user participant")
                else:
                    raise ValueError("Unsupported participant type.")
