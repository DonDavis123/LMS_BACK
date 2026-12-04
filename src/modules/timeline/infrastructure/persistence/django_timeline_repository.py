from datetime import datetime
from uuid import UUID

from django.db import transaction
from django.db.models import Prefetch

from src.modules.timeline.infrastructure.signals import timeline_event_recorded
from src.modules.accounts.infrastructure.persistence.django_account_model import DjangoAccountModel
from src.modules.calls.infrastructure.persistence.models.django_call_model import DjangoCallModel
from src.modules.contacts.infrastructure.persistence.django_contact_model import DjangoContactModel
from src.modules.deals.infrastructure.persistence.models.django_deal_model import DjangoDealModel
from src.modules.leads.infrastructure.persistence.django_lead_model import DjangoLeadModel
from src.modules.meetings.infrastructure.persistence.models.django_meeting_model import DjangoMeetingModel
from src.modules.tasks.infrastructure.persistence.models.django_task_model import DjangoTaskModel
from src.modules.shared.infrastructure.persistence.record_visibility import (
    account_visibility,
    call_visibility,
    contact_visibility,
    deal_visibility,
    lead_visibility,
    meeting_visibility,
    task_visibility,
)
from src.modules.timeline.application.interfaces.timeline_repository import TimelineRepository
from src.modules.timeline.infrastructure.persistence.models import TimelineEvent, TimelineEventTarget


class DjangoTimelineRepository(TimelineRepository):
    def __init__(self, *, company_id: UUID, visible_to_user_id: UUID | None = None):
        if company_id is None:
            raise ValueError("company_id is required.")
        self._company_id = company_id
        # Set for restricted roles (Relationship Manager): a timeline can only
        # be read for the records they are allowed to see.
        self._visible_to_user_id = visible_to_user_id

    def _base_queryset(self):
        return TimelineEvent.objects.filter(company_id=self._company_id)
    def record(
        self,
        *,
        event_type: str,
        actor_id: UUID,
        message: str,
        metadata: dict,
        targets: list[tuple[str, UUID]],
        created_at: datetime | None = None,
    ) -> None:
        event_kwargs = {
            "company_id": self._company_id,
            "event_type": event_type,
            "actor_id": actor_id,
            "message": message,
            "metadata": metadata,
        }
        if created_at is not None:
            event_kwargs["created_at"] = created_at

        with transaction.atomic():
            event = self._base_queryset().create(**event_kwargs)
            TimelineEventTarget.objects.bulk_create([
                TimelineEventTarget(
                    event=event,
                    entity_type=entity_type,
                    entity_id=entity_id,
                )
                for entity_type, entity_id in targets
            ])
            # Inside the atomic block: listeners see the committed-to-be rows.
            timeline_event_recorded.send(
                sender=self.__class__,
                event_type=event_type,
                company_id=self._company_id,
                targets=targets,
            )

    def count_by_actor_id(self, actor_id: UUID) -> int:
        return self._base_queryset().filter(
            actor_id=actor_id,
            is_deleted=False,
        ).count()

    def get_for_entity(self, entity_type: str, entity_id: UUID) -> list[dict]:
        rows = (
            TimelineEventTarget.objects
            .filter(event__company_id=self._company_id, 
                entity_type=entity_type,
                entity_id=entity_id,
                is_deleted=False,
                event__is_deleted=False,
            )
            .select_related("event", "event__actor")
            .prefetch_related(
                Prefetch(
                    "event__targets",
                    queryset=TimelineEventTarget.objects.filter(event__company_id=self._company_id, is_deleted=False),
                )
            )
            .order_by("-event__created_at", "-event__id")
        )
        result = []
        seen = set()
        for row in rows:
            if row.event_id in seen:
                continue
            seen.add(row.event_id)
            event = row.event
            result.append({
                "id": event.id,
                "event_type": event.event_type,
                "actor": {
                    "id": event.actor_id,
                    "name": getattr(event.actor, "name", event.actor.email),
                },
                "message": event.message,
                "metadata": event.metadata,
                "created_at": event.created_at,
                "targets": [
                    {"entity_type": target.entity_type, "entity_id": target.entity_id}
                    for target in event.targets.all()
                ],
            })
        return result

    def get_latest_for_entities(
        self,
        entity_type: str,
        entity_ids: list[UUID],
        event_type_prefix: str | None = None,
    ) -> dict[UUID, dict]:
        ids = list(entity_ids)
        if not ids:
            return {}

        rows = TimelineEventTarget.objects.filter(
            event__company_id=self._company_id,
            entity_type=entity_type,
            entity_id__in=ids,
            is_deleted=False,
            event__is_deleted=False,
        )
        if event_type_prefix:
            rows = rows.filter(event__event_type__startswith=event_type_prefix)

        # One row per entity: the newest event (DISTINCT ON entity_id).
        rows = (
            rows.select_related("event", "event__actor")
            .order_by("entity_id", "-event__created_at", "-event__id")
            .distinct("entity_id")
        )

        latest: dict[UUID, dict] = {}
        for row in rows:
            event = row.event
            actor_name = getattr(event.actor, "name", None) or event.actor.email
            latest[row.entity_id] = {
                "id": event.id,
                "event_type": event.event_type,
                "actor": {"id": event.actor_id, "name": actor_name},
                "message": event.message,
                "metadata": event.metadata,
                "created_at": event.created_at,
            }
        return latest

    def get_targets_with_client_ref(
        self,
        *,
        event_type: str,
        client_ref: str,
        targets: list[tuple[str, UUID]],
    ) -> set[tuple[str, UUID]]:
        wanted = set(targets)
        if not wanted:
            return set()

        # One query for every target. The two __in filters can match a
        # (type, id) combination that was not asked for, so the exact pairs
        # are checked again below.
        rows = TimelineEventTarget.objects.filter(
            event__company_id=self._company_id,
            event__event_type=event_type,
            event__metadata__client_ref=client_ref,
            event__is_deleted=False,
            is_deleted=False,
            entity_type__in={entity_type for entity_type, _ in wanted},
            entity_id__in={entity_id for _, entity_id in wanted},
        ).values_list("entity_type", "entity_id")

        return {row for row in rows if row in wanted}

    def soft_delete_by_entity(
        self,
        entity_type: str,
        entity_id: UUID,
    ) -> None:
        # Soft-delete only the target belonging to the deleted entity.
        # A TimelineEvent can legitimately target multiple entities (for example,
        # a Task linked to both a Contact and an Account), so the event itself
        # must remain active while it still has another active target.
        target_qs = TimelineEventTarget.objects.filter(
            event__company_id=self._company_id,
            entity_type=entity_type,
            entity_id=entity_id,
            is_deleted=False,
        )
        event_ids = list(target_qs.values_list("event_id", flat=True))
        target_qs.update(is_deleted=True)

        if not event_ids:
            return

        active_event_ids = TimelineEventTarget.objects.filter(
            event__company_id=self._company_id,
            event_id__in=event_ids,
            is_deleted=False,
        ).values_list("event_id", flat=True).distinct()

        self._base_queryset().filter(
            id__in=event_ids,
        ).exclude(
            id__in=active_event_ids,
        ).update(
            is_deleted=True,
        )

    def entity_exists(self, entity_type: str, entity_id: UUID) -> bool:
        models = {
            "LEAD": DjangoLeadModel,
            "CONTACT": DjangoContactModel,
            "ACCOUNT": DjangoAccountModel,
            "TASK": DjangoTaskModel,
            "MEETING": DjangoMeetingModel,
            "CALL": DjangoCallModel,
            "DEAL": DjangoDealModel,
        }
        model = models.get(entity_type)
        if model is None:
            raise ValueError("Unsupported timeline entity type.")
        queryset = model.objects.filter(id=entity_id, company_id=self._company_id, is_deleted=False)
        if self._visible_to_user_id is not None:
            visibility = {
                "LEAD": lead_visibility,
                "CONTACT": contact_visibility,
                "ACCOUNT": account_visibility,
                "TASK": task_visibility,
                "MEETING": meeting_visibility,
                "CALL": call_visibility,
                "DEAL": deal_visibility,
            }.get(entity_type)
            if visibility is None:
                # Unknown entity types are closed to restricted roles.
                return False
            queryset = queryset.filter(visibility(self._company_id, self._visible_to_user_id))
        return queryset.exists()
