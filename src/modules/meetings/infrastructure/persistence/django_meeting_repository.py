from dataclasses import dataclass
from uuid import UUID
from datetime import datetime

from django.db import IntegrityError, transaction
from django.db.models import OuterRef, Q, Subquery
from django.db.models.functions import Coalesce, Lower
from django.utils import timezone

from src.modules.meetings.application.dto.get_meeting import (
    GetMeetingDTO,
    MeetingParticipantDTO,
    MeetingRelatedRecordDTO,
)
from src.modules.meetings.application.dto.get_meetings import GetMeetingsDTO
from src.modules.meetings.application.dto.participant_group import ParticipantGroup
from src.modules.meetings.application.dto.related_group import RelatedGroup
from src.modules.meetings.application.interfaces.meeting_repository import MeetingRepository
from src.modules.meetings.domain.entities.meeting import Meeting
from src.modules.meetings.domain.enums.conference_provider import ConferenceProvider
from src.modules.meetings.domain.enums.conference_status import ConferenceStatus
from src.modules.meetings.domain.enums.meeting_participant_type import MeetingParticipantType
from src.modules.meetings.domain.enums.meeting_related_record_type import MeetingRelatedRecordType
from src.modules.shared.application.dto.list_query import ListQuery, PaginatedResult
from src.modules.shared.infrastructure.persistence.record_visibility import meeting_visibility
from src.modules.shared.infrastructure.persistence.ordering import (
    SortableField,
    apply_ordering,
)

from src.modules.contacts.infrastructure.persistence.django_contact_model import DjangoContactModel
from src.modules.leads.infrastructure.persistence.django_lead_model import DjangoLeadModel
from src.modules.users.infrastructure.persistence.models import User as DjangoUserModel

from .models import (
    DjangoMeetingModel,
    DjangoMeetingParticipantModel,
    DjangoMeetingRelatedRecordModel,
)


class DjangoMeetingRepository(MeetingRepository):
    def __init__(self, *, company_id: UUID, visible_to_user_id: UUID | None = None):
        if company_id is None:
            raise ValueError("company_id is required.")
        self._company_id = company_id
        # Set for restricted roles (Relationship Manager): only the meetings
        # they host / attend or that are linked to their leads / contacts.
        self._visible_to_user_id = visible_to_user_id

    def _base_queryset(self):
        queryset = DjangoMeetingModel.objects.filter(company_id=self._company_id)
        if self._visible_to_user_id is not None:
            queryset = queryset.filter(
                meeting_visibility(self._company_id, self._visible_to_user_id)
            )
        return queryset
    """Django persistence implementation of the Meeting repository contract."""

    def save(self, meeting: Meeting) -> Meeting:
        model, _ = self._base_queryset().update_or_create(
            id=meeting.id,
            defaults={
                "company_id": self._company_id,
                "title": meeting.title,
                "description": meeting.description,
                "location": meeting.location,
                "is_all_day": meeting.is_all_day,
                "start_at": meeting.start_at,
                "end_at": meeting.end_at,
                "reminder_at": meeting.reminder_at,
                "host_id": meeting.host_id,
                "created_by_id": meeting.created_by_id,
                "is_deleted": meeting.is_deleted,
                "meet_link": meeting.meet_link,
                "external_event_id": meeting.external_event_id,
                "conference_provider": (
                    meeting.conference_provider.value if meeting.conference_provider else None
                ),
                "conference_status": meeting.conference_status.value,
                "conference_error": meeting.conference_error,
                "calendar_owner_id": meeting.calendar_owner_id,
                "participant_reminder_for": meeting.participant_reminder_for,
                "send_email_notifications": meeting.send_email_notifications,
                "reminder_offsets": meeting.reminder_offsets,
                "reminders_sent_for": meeting.reminders_sent_for or [],
                "reminder_subject": meeting.reminder_subject,
                "reminder_message": meeting.reminder_message,
            },
        )
        return self._to_domain(model)

    def save_with_relationships(
        self,
        meeting: Meeting,
        related_groups: tuple[RelatedGroup, ...] = (),
        participant_groups: tuple[ParticipantGroup, ...] = (),
    ) -> Meeting:
        with transaction.atomic():
            saved = self.save(meeting)
            self._replace_relationships_locked(
                saved.id, related_groups, participant_groups,
            )
            return self._to_domain(self._base_queryset().get(id=saved.id))

    def get_by_id(self, meeting_id: UUID) -> Meeting | None:
        try:
            model = self._base_queryset().get(id=meeting_id, is_deleted=False)
        except DjangoMeetingModel.DoesNotExist:
            return None
        return self._to_domain(model)

    def get_by_id_with_details(self, meeting_id: UUID) -> GetMeetingDTO | None:
        try:
            model = (
                self._base_queryset()
                .select_related("host", "created_by")
                .get(id=meeting_id, is_deleted=False)
            )
        except DjangoMeetingModel.DoesNotExist:
            return None

        related_rows = (
            DjangoMeetingRelatedRecordModel.objects
            .filter(meeting__company_id=self._company_id, meeting_id=meeting_id)
            .filter(
                Q(lead__isnull=True) | Q(lead__is_deleted=False)
            )
            .filter(
                Q(contact__isnull=True) | Q(contact__is_deleted=False)
            )
            .select_related("lead", "contact")
            .order_by("record_type", "id")
        )
        participant_rows = (
            DjangoMeetingParticipantModel.objects
            .filter(meeting__company_id=self._company_id, meeting_id=meeting_id)
            .select_related("lead", "contact", "user")
            .order_by("id")
        )

        related = []
        for row in related_rows:
            if row.record_type == MeetingRelatedRecordType.LEAD.value and row.lead:
                related.append(MeetingRelatedRecordDTO(row.lead_id, MeetingRelatedRecordType.LEAD, row.lead.name, row.lead.email))
            elif row.record_type == MeetingRelatedRecordType.CONTACT.value and row.contact:
                related.append(MeetingRelatedRecordDTO(row.contact_id, MeetingRelatedRecordType.CONTACT, row.contact.name, row.contact.email))

        participants = []
        for row in participant_rows:
            if row.participant_type == MeetingParticipantType.LEAD.value and row.lead:
                participants.append(MeetingParticipantDTO(row.lead_id, MeetingParticipantType.LEAD, row.lead.name, row.lead.email))
            elif row.participant_type == MeetingParticipantType.CONTACT.value and row.contact:
                participants.append(MeetingParticipantDTO(row.contact_id, MeetingParticipantType.CONTACT, row.contact.name, row.contact.email))
            elif row.participant_type == MeetingParticipantType.USER.value and row.user:
                participants.append(MeetingParticipantDTO(row.user_id, MeetingParticipantType.USER, row.user.name, row.user.google_email or row.user.email))

        return GetMeetingDTO(
            meeting=self._to_domain(model),
            host_id=model.host_id,
            host_name=model.host.name,
            created_by_id=model.created_by_id,
            created_by_name=model.created_by.name,
            related_to=tuple(related),
            participants=tuple(participants),
        )

    SORTABLE_FIELDS = {
        "title": SortableField("title", is_text=True),
        "start_at": SortableField("start_at"),
        "end_at": SortableField("end_at"),
        # Annotation added in get_all(); only present when the list is
        # actually sorted by "Related To".
        "related_to": SortableField("related_to_sort"),
        "host": SortableField("host__name", is_text=True),
        "created_at": SortableField("created_at"),
    }

    def get_all(self, query: ListQuery) -> PaginatedResult[GetMeetingsDTO]:
        # Only the columns the list shows; the host join reads just the name
        # (the full user row is never needed here).
        queryset = (
            self._base_queryset()
            .select_related("host")
            .only(
                "id",
                "title",
                "start_at",
                "end_at",
                "reminder_at",
                "meet_link",
                "conference_status",
                "host",
                "host__name",
            )
            .filter(is_deleted=False)
        )
        if query.sort_by == "related_to":
            first_related_name = (
                DjangoMeetingRelatedRecordModel.objects
                .filter(meeting__company_id=self._company_id, meeting_id=OuterRef("pk"))
                .annotate(record_name=Coalesce(Lower("lead__name"), Lower("contact__name")))
                .order_by("id")
                .values("record_name")[:1]
            )
            queryset = queryset.annotate(related_to_sort=Subquery(first_related_name))
        queryset = apply_ordering(queryset, query, self.SORTABLE_FIELDS)
        total = queryset.count()
        offset = (query.page - 1) * query.page_size
        models = list(queryset[offset:offset + query.page_size])
        meeting_ids = [model.id for model in models]

        related_by_meeting: dict[UUID, list[tuple[MeetingRelatedRecordType, str]]] = {meeting_id: [] for meeting_id in meeting_ids}
        if meeting_ids:
            rows = (
                DjangoMeetingRelatedRecordModel.objects
                .filter(meeting__company_id=self._company_id, meeting_id__in=meeting_ids)
                .filter(Q(lead__isnull=True) | Q(lead__is_deleted=False))
                .filter(Q(contact__isnull=True) | Q(contact__is_deleted=False))
                .select_related("lead", "contact")
                .order_by("record_type", "id")
            )
            for row in rows:
                if row.record_type == MeetingRelatedRecordType.LEAD.value and row.lead:
                    related_by_meeting[row.meeting_id].append((MeetingRelatedRecordType.LEAD, row.lead.name))
                elif row.record_type == MeetingRelatedRecordType.CONTACT.value and row.contact:
                    related_by_meeting[row.meeting_id].append((MeetingRelatedRecordType.CONTACT, row.contact.name))

        contacts_by_meeting: dict[UUID, list[str]] = {meeting_id: [] for meeting_id in meeting_ids}
        if meeting_ids:
            rows = (
                DjangoMeetingParticipantModel.objects
                .filter(meeting__company_id=self._company_id, meeting_id__in=meeting_ids, participant_type=MeetingParticipantType.CONTACT.value, contact__is_deleted=False)
                .select_related("contact")
                .order_by("id")
            )
            for row in rows:
                if row.contact:
                    contacts_by_meeting[row.meeting_id].append(row.contact.name)

        results = []
        for model in models:
            related = related_by_meeting[model.id]
            related_type = related[0][0] if related else None
            related_contact_names = [
                name for item_type, name in related
                if item_type == MeetingRelatedRecordType.CONTACT
            ]
            contact_names = tuple(dict.fromkeys(related_contact_names + contacts_by_meeting[model.id]))
            results.append(
                GetMeetingsDTO(
                    id=model.id,
                    title=model.title,
                    start_at=model.start_at,
                    end_at=model.end_at,
                    reminder_at=model.reminder_at,
                    related_to_type=related_type,
                    related_to_names=tuple(name for _, name in related),
                    related_to_items=tuple((item_type, name) for item_type, name in related),
                    contact_names=contact_names,
                    host_id=model.host_id,
                    host_name=model.host.name,
                    meet_link=model.meet_link,
                    conference_status=model.conference_status,
                )
            )

        return PaginatedResult(results=results, page=query.page, page_size=query.page_size, total=total)

    def get_by_start_at_range(self, start_at: datetime, end_at: datetime) -> list[Meeting]:
        models = (
            self._base_queryset()
            .filter(
                is_deleted=False,
                start_at__gte=start_at,
                start_at__lt=end_at,
            )
            .order_by("start_at", "id")
        )
        return [self._to_domain(model) for model in models]

    def get_conference_meetings_not_ended(self, as_of: datetime) -> list[Meeting]:
        models = (
            self._base_queryset()
            .filter(
                is_deleted=False,
                conference_status=ConferenceStatus.CREATED.value,
                meet_link__isnull=False,
                end_at__gt=as_of,
            )
            .exclude(meet_link="")
            .order_by("start_at", "id")
        )
        return [self._to_domain(model) for model in models]

    def get_email_reminder_candidates(self, as_of: datetime) -> list[Meeting]:
        models = (
            self._base_queryset()
            .filter(
                is_deleted=False,
                end_at__gt=as_of,
            )
            # Reminders chosen on the form are emailed even when invitations
            # are off; older meetings follow the email switch as before.
            .filter(Q(send_email_notifications=True) | Q(reminder_offsets__isnull=False))
            .order_by("start_at", "id")
        )
        return [
            self._to_domain(model)
            for model in models
            if model.send_email_notifications or model.reminder_offsets
        ]

    def replace_relationships(
        self,
        meeting_id: UUID,
        related_groups: tuple[RelatedGroup, ...],
        participant_groups: tuple[ParticipantGroup, ...],
    ) -> None:
        with transaction.atomic():
            self._lock_active_meeting(meeting_id)
            self._replace_relationships_locked(
                meeting_id, related_groups, participant_groups,
            )

    def soft_delete_by_id(self, meeting_id: UUID) -> Meeting | None:
        with transaction.atomic():
            try:
                model = self._base_queryset().select_for_update().get(id=meeting_id, is_deleted=False)
            except DjangoMeetingModel.DoesNotExist:
                return None
            model.is_deleted = True
            model.save(update_fields=["is_deleted", "updated_at"])
            return self._to_domain(model)

    def count_by_host_id(self, host_id: UUID) -> int:
        return self._base_queryset().filter(host_id=host_id).count()

    def transfer_host(
        self,
        from_user_id: UUID,
        to_user_id: UUID,
    ) -> int:
        # Only the host changes; created_by and participants are untouched.
        return self._base_queryset().filter(
            host_id=from_user_id,
        ).update(
            host_id=to_user_id,
            updated_at=timezone.now(),
        )

    def add_related_records(
        self,
        meeting_id: UUID,
        record_type: MeetingRelatedRecordType,
        record_ids: tuple[UUID, ...],
    ) -> None:
        with transaction.atomic():
            self._add_related_records_locked(meeting_id, record_type, record_ids)

    def add_participants(
        self,
        meeting_id: UUID,
        participant_type: MeetingParticipantType,
        participant_ids: tuple[UUID, ...],
    ) -> None:
        with transaction.atomic():
            self._add_participants_locked(meeting_id, participant_type, participant_ids)

    def soft_delete_if_orphaned(
        self,
        record_type: MeetingRelatedRecordType,
        record_id: UUID,
    ) -> list[UUID]:
        if record_type not in {MeetingRelatedRecordType.LEAD, MeetingRelatedRecordType.CONTACT}:
            raise ValueError("Only Lead or Contact records can trigger Meeting orphan cleanup.")

        with transaction.atomic():
            field = "lead_id" if record_type == MeetingRelatedRecordType.LEAD else "contact_id"
            candidate_ids = list(
                DjangoMeetingRelatedRecordModel.objects
                .filter(meeting__company_id=self._company_id, record_type=record_type.value, **{field: record_id})
                .values_list("meeting_id", flat=True)
                .distinct()
            )
            deleted_ids: list[UUID] = []
            for meeting_id in candidate_ids:
                related_rows = DjangoMeetingRelatedRecordModel.objects.filter(
                    meeting__company_id=self._company_id, meeting_id=meeting_id
                )
                if not related_rows.exists():
                    continue
                # A meeting can relate to leads and contacts at once, so it is
                # only orphaned when no active record of either type is left.
                active_exists = related_rows.filter(
                    Q(lead__isnull=False, lead__is_deleted=False)
                    | Q(contact__isnull=False, contact__is_deleted=False)
                ).exists()
                if active_exists:
                    continue
                updated = self._base_queryset().filter(id=meeting_id, is_deleted=False).update(is_deleted=True)
                if updated:
                    deleted_ids.append(meeting_id)
            return deleted_ids

    def _replace_relationships_locked(
        self,
        meeting_id: UUID,
        related_groups: tuple[RelatedGroup, ...],
        participant_groups: tuple[ParticipantGroup, ...],
    ) -> None:
        self._lock_active_meeting(meeting_id)
        self._validate_related_groups(related_groups)
        self._validate_participant_groups(participant_groups)
        DjangoMeetingRelatedRecordModel.objects.filter(meeting__company_id=self._company_id, meeting_id=meeting_id).delete()
        DjangoMeetingParticipantModel.objects.filter(meeting__company_id=self._company_id, meeting_id=meeting_id).delete()

        for group in related_groups:
            if group.record_ids:
                self._add_related_records_locked(meeting_id, group.record_type, group.record_ids)
        for group in participant_groups:
            if group.participant_ids:
                self._add_participants_locked(meeting_id, group.participant_type, group.participant_ids)

    @staticmethod
    def _validate_related_groups(groups: tuple[RelatedGroup, ...]) -> None:
        # Leads and contacts can be mixed freely; the same record cannot be
        # listed twice, and each type may appear in only one group.
        seen_types: set[MeetingRelatedRecordType] = set()
        for group in groups:
            if not group.record_ids:
                continue
            if group.record_type in seen_types:
                raise ValueError("Duplicate related records are not allowed.")
            seen_types.add(group.record_type)
            if len(group.record_ids) != len(set(group.record_ids)):
                raise ValueError("Duplicate related records are not allowed.")

    @staticmethod
    def _validate_participant_groups(groups: tuple[ParticipantGroup, ...]) -> None:
        seen: set[UUID] = set()
        for group in groups:
            if len(group.participant_ids) != len(set(group.participant_ids)):
                raise ValueError("Duplicate participants are not allowed.")
            for participant_id in group.participant_ids:
                if participant_id in seen:
                    raise ValueError("The same participant cannot be added more than once.")
                seen.add(participant_id)

    def _add_related_records_locked(self, meeting_id, record_type, record_ids):
        self._lock_active_meeting(meeting_id)
        self._validate_unique_ids(record_ids, "related records")
        if record_type == MeetingRelatedRecordType.LEAD:
            valid_ids = set(DjangoLeadModel.objects.filter(company_id=self._company_id, id__in=record_ids, is_deleted=False).values_list("id", flat=True))
        elif record_type == MeetingRelatedRecordType.CONTACT:
            valid_ids = set(DjangoContactModel.objects.filter(company_id=self._company_id, id__in=record_ids, is_deleted=False).values_list("id", flat=True))
        else:
            raise ValueError(f"Unsupported related record type: {record_type}.")
        if valid_ids != set(record_ids):
            raise ValueError("Related record not found.")
        rows = []
        for record_id in record_ids:
            if record_type == MeetingRelatedRecordType.LEAD:
                rows.append(DjangoMeetingRelatedRecordModel(meeting_id=meeting_id, record_type=record_type.value, lead_id=record_id))
            elif record_type == MeetingRelatedRecordType.CONTACT:
                rows.append(DjangoMeetingRelatedRecordModel(meeting_id=meeting_id, record_type=record_type.value, contact_id=record_id))
            else:
                raise ValueError(f"Unsupported related record type: {record_type}.")
        try:
            DjangoMeetingRelatedRecordModel.objects.bulk_create(rows)
        except IntegrityError as exc:
            raise ValueError("Duplicate or invalid Meeting Related To record.") from exc

    def _add_participants_locked(self, meeting_id, participant_type, participant_ids):
        self._lock_active_meeting(meeting_id)
        self._validate_unique_ids(participant_ids, "participants")
        if participant_type == MeetingParticipantType.LEAD:
            valid_ids = set(DjangoLeadModel.objects.filter(company_id=self._company_id, id__in=participant_ids, is_deleted=False).values_list("id", flat=True))
        elif participant_type == MeetingParticipantType.CONTACT:
            valid_ids = set(DjangoContactModel.objects.filter(company_id=self._company_id, id__in=participant_ids, is_deleted=False).values_list("id", flat=True))
        elif participant_type == MeetingParticipantType.USER:
            valid_ids = set(DjangoUserModel.objects.filter(company_id=self._company_id, id__in=participant_ids, is_active=True).values_list("id", flat=True))
        else:
            raise ValueError(f"Unsupported participant type: {participant_type}.")
        if valid_ids != set(participant_ids):
            raise ValueError("Meeting participant not found.")
        rows = []
        for participant_id in participant_ids:
            if participant_type == MeetingParticipantType.LEAD:
                rows.append(DjangoMeetingParticipantModel(meeting_id=meeting_id, participant_type=participant_type.value, lead_id=participant_id))
            elif participant_type == MeetingParticipantType.USER:
                rows.append(DjangoMeetingParticipantModel(meeting_id=meeting_id, participant_type=participant_type.value, user_id=participant_id))
            elif participant_type == MeetingParticipantType.CONTACT:
                rows.append(DjangoMeetingParticipantModel(meeting_id=meeting_id, participant_type=participant_type.value, contact_id=participant_id))
            else:
                raise ValueError(f"Unsupported participant type: {participant_type}.")
        try:
            DjangoMeetingParticipantModel.objects.bulk_create(rows)
        except IntegrityError as exc:
            raise ValueError("Duplicate or invalid Meeting participant.") from exc

    @staticmethod
    def _validate_unique_ids(
        record_ids: tuple[UUID, ...],
        label: str,
    ) -> None:
        if len(record_ids) != len(set(record_ids)):
            raise ValueError(f"Duplicate {label} are not allowed.")

    def _lock_active_meeting(self, meeting_id: UUID) -> DjangoMeetingModel:
        try:
            return self._base_queryset().select_for_update().get(id=meeting_id, is_deleted=False)
        except DjangoMeetingModel.DoesNotExist as exc:
            raise ValueError("Active Meeting was not found.") from exc

    @staticmethod
    def _to_domain(model: DjangoMeetingModel) -> Meeting:
        return Meeting(
            id=model.id,
            title=model.title,
            description=model.description,
            location=model.location,
            is_all_day=model.is_all_day,
            start_at=model.start_at,
            end_at=model.end_at,
            reminder_at=model.reminder_at,
            host_id=model.host_id,
            created_by_id=model.created_by_id,
            created_at=model.created_at,
            updated_at=model.updated_at,
            is_deleted=model.is_deleted,
            meet_link=model.meet_link,
            external_event_id=model.external_event_id,
            conference_provider=(
                ConferenceProvider(model.conference_provider)
                if model.conference_provider
                else None
            ),
            conference_status=ConferenceStatus(model.conference_status),
            conference_error=model.conference_error,
            calendar_owner_id=model.calendar_owner_id,
            participant_reminder_for=model.participant_reminder_for,
            send_email_notifications=model.send_email_notifications,
            reminder_offsets=model.reminder_offsets,
            reminders_sent_for=list(model.reminders_sent_for or []),
            reminder_subject=model.reminder_subject,
            reminder_message=model.reminder_message,
        )
