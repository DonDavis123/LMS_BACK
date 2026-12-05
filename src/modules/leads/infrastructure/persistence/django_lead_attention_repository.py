from collections import defaultdict
from datetime import datetime
from typing import Iterable, Sequence
from uuid import UUID

from django.db.models import F, Max, Q
from django.db.models.functions import Lower, Trim
from django.utils import timezone

from src.modules.calls.domain.enums.call_status import CallStatus
from src.modules.calls.infrastructure.persistence.models import DjangoCallModel
from src.modules.companies.infrastructure.persistence.django_company_model import (
    DjangoCompanyModel,
)
from src.modules.leads.application.dto.lead_attention import DueLead
from src.modules.leads.application.interfaces.lead_attention_repository import (
    LeadAttentionRepository,
)
from src.modules.leads.domain.services.lead_attention_policy import (
    DEFAULT_EXCLUDED_STATUSES,
    DEFAULT_NO_ACTION_HOURS,
    LeadAttentionInput,
    compute_next_action_due_at,
)
from src.modules.picklists.infrastructure.persistence.django_picklist_option_model import (
    DjangoPicklistOptionModel,
)
from src.modules.tasks.domain.enums.task_status import TaskStatus
from src.modules.tasks.infrastructure.persistence.models import DjangoTaskModel
from src.modules.timeline.domain.enums.timeline_event_type import TimelineEventType
from src.modules.timeline.infrastructure.persistence.models import TimelineEventTarget

from .django_lead_model import DjangoLeadModel

# Timeline events that count as an action on a lead. LEAD_UPDATED only counts
# when the edit included the status (see _last_timeline_actions).
_ACTION_EVENT_TYPES = [
    TimelineEventType.EMAIL_COMPOSED.value,
    TimelineEventType.LEAD_STATUS_CHANGED.value,
]


_EMAIL_EVENT_TYPES = [TimelineEventType.EMAIL_COMPOSED.value]


def action_event_q(
    event_types: Sequence[str] = _ACTION_EVENT_TYPES,
    include_status_edits: bool = True,
) -> Q:
    """Timeline events (on ``event__``) that count as an action on a lead.

    Shared by the next-action deadline and the "No activity" list filter so
    both agree on what an action is.
    """
    q = Q(event__event_type__in=event_types)
    if include_status_edits:
        # A status edit combined with other fields is logged as a
        # LEAD_UPDATED whose metadata lists the changed fields.
        q |= Q(
            event__event_type=TimelineEventType.LEAD_UPDATED.value,
            event__metadata__changes__has_key="lead_status",
        )
    return q


class DjangoLeadAttentionRepository(LeadAttentionRepository):
    CHUNK_SIZE = 500

    def __init__(self, *, company_id: UUID):
        if company_id is None:
            raise ValueError("company_id is required.")
        self._company_id = company_id

    # ------------------------------------------------------------ settings

    def _load_settings(self) -> tuple[int, int | None, frozenset[str]]:
        """Company alert settings and the statuses that stop alerts."""
        company = (
            DjangoCompanyModel.objects.filter(pk=self._company_id)
            .values("lead_no_action_hours", "lead_stale_days")
            .first()
        )
        no_action_hours = DEFAULT_NO_ACTION_HOURS
        stale_days = None
        if company is not None:
            no_action_hours = company["lead_no_action_hours"]
            stale_days = company["lead_stale_days"]

        # Inactive options count too: a lead may still carry an old status.
        options = list(
            DjangoPicklistOptionModel.objects.filter(
                company_id=self._company_id, module="leads", field="lead_status"
            ).values_list("value", "stops_inactivity_alerts")
        )
        if not options:
            # Not seeded yet: fall back to the built-in list. If rows exist
            # but none is flagged, nothing is excluded.
            excluded = DEFAULT_EXCLUDED_STATUSES
        else:
            excluded = frozenset(
                value.strip().casefold() for value, flag in options if flag
            )
        return no_action_hours, stale_days, excluded

    # ------------------------------------------------------------ recompute

    def recompute(self, lead_ids: Iterable[UUID]) -> list[UUID]:
        ids = list(dict.fromkeys(lead_ids))
        if not ids:
            return []
        settings_ = self._load_settings()
        changed: list[UUID] = []
        for start in range(0, len(ids), self.CHUNK_SIZE):
            changed += self._recompute_chunk(
                ids[start : start + self.CHUNK_SIZE], settings_
            )
        return changed

    def _recompute_chunk(
        self, ids: list[UUID], settings_: tuple[int, int | None, frozenset[str]]
    ) -> list[UUID]:
        no_action_hours, stale_days, excluded = settings_
        # At most 5 queries per chunk: leads, tasks, calls, timeline (+ updates).
        leads = list(
            DjangoLeadModel.objects.filter(company_id=self._company_id, pk__in=ids)
            .values(
                "id",
                "created_at",
                "lead_status",
                "is_deleted",
                "is_converted",
                "next_action_due_at",
                "status_follow_up_due_at",
                "status_follow_up_set_at",
            )
        )
        if not leads:
            return []

        open_tasks: dict[UUID, list] = defaultdict(list)
        last_action: dict[UUID, datetime] = {}

        # Latest real follow-up (completed call / task, email), NOT counting
        # the status change that set the follow-up: it satisfies that follow-up.
        last_follow_up_work: dict[UUID, datetime] = {}

        def note_action(
            lead_id: UUID, when: datetime | None, *, work: bool = True
        ) -> None:
            if when is None:
                return
            if lead_id not in last_action or when > last_action[lead_id]:
                last_action[lead_id] = when
            if work and (
                lead_id not in last_follow_up_work
                or when > last_follow_up_work[lead_id]
            ):
                last_follow_up_work[lead_id] = when

        for lead_id, due_date, status, updated_at in DjangoTaskModel.objects.filter(
            company_id=self._company_id, lead_id__in=ids, is_deleted=False
        ).values_list("lead_id", "due_date", "status", "updated_at"):
            if status == TaskStatus.COMPLETED.value:
                note_action(lead_id, updated_at)
            elif due_date is not None:
                open_tasks[lead_id].append(due_date)

        pending_calls: dict[UUID, list] = defaultdict(list)
        pending_statuses = {CallStatus.PLANNED.value, CallStatus.MISSED.value}
        for lead_id, start_time, status in DjangoCallModel.objects.filter(
            company_id=self._company_id, lead_id__in=ids, is_deleted=False
        ).values_list("lead_id", "call_start_time", "status"):
            if status == CallStatus.COMPLETED.value:
                note_action(lead_id, start_time)
            elif status in pending_statuses:
                pending_calls[lead_id].append(start_time)

        for lead_id, when in self._last_timeline_actions(
            ids, event_types=_EMAIL_EVENT_TYPES, include_status_edits=False
        ).items():
            note_action(lead_id, when)
        for lead_id, when in self._last_timeline_actions(
            ids, event_types=[TimelineEventType.LEAD_STATUS_CHANGED.value]
        ).items():
            note_action(lead_id, when, work=False)

        tz = timezone.get_current_timezone()
        changed: list[UUID] = []
        for row in leads:
            lead_id = row["id"]
            follow_up_due = row["status_follow_up_due_at"]
            set_at = row["status_follow_up_set_at"]
            worked_at = last_follow_up_work.get(lead_id)
            if (
                follow_up_due is not None
                and set_at is not None
                and worked_at is not None
                and worked_at > set_at
            ):
                # Someone already followed up after the status change.
                follow_up_due = None
            due_at = compute_next_action_due_at(
                LeadAttentionInput(
                    created_at=row["created_at"],
                    lead_status=row["lead_status"],
                    is_deleted=row["is_deleted"],
                    is_converted=row["is_converted"],
                    open_task_due_dates=open_tasks.get(lead_id, ()),
                    pending_call_times=pending_calls.get(lead_id, ()),
                    last_action_at=last_action.get(lead_id),
                    status_follow_up_due_at=follow_up_due,
                ),
                tz=tz,
                excluded_statuses=excluded,
                no_action_hours=no_action_hours,
                stale_days=stale_days,
            )
            if due_at == row["next_action_due_at"]:
                continue
            # .update(), never .save(): no signal, so no recompute loop.
            # next_action_notified_for is left alone so a changed deadline
            # re-arms the alert by comparison.
            if DjangoLeadModel.objects.filter(
                pk=lead_id, company_id=self._company_id
            ).update(next_action_due_at=due_at):
                changed.append(lead_id)
        return changed

    def _last_timeline_actions(
        self,
        ids: list[UUID],
        *,
        event_types: Sequence[str] = _ACTION_EVENT_TYPES,
        include_status_edits: bool = True,
    ) -> dict[UUID, datetime]:
        rows = (
            TimelineEventTarget.objects.filter(
                entity_type="LEAD",
                entity_id__in=ids,
                is_deleted=False,
                event__is_deleted=False,
                event__company_id=self._company_id,
            )
            .filter(action_event_q(event_types, include_status_edits))
            .values("entity_id")
            .annotate(last=Max("event__created_at"))
        )
        return {row["entity_id"]: row["last"] for row in rows}

    def _scope_queryset(self):
        # Open leads, plus any lead still holding a deadline (so a lead that
        # just closed or converted has it cleared).
        return DjangoLeadModel.objects.filter(company_id=self._company_id).filter(
            Q(is_deleted=False, is_converted=False)
            | Q(next_action_due_at__isnull=False)
        )

    def _recompute_queryset(self, queryset) -> list[UUID]:
        ids = list(queryset.order_by("id").values_list("id", flat=True))
        return self.recompute(ids)

    def recompute_all(self) -> list[UUID]:
        return self._recompute_queryset(self._scope_queryset())

    def recompute_for_statuses(self, statuses: Sequence[str]) -> list[UUID]:
        wanted = [status.strip().casefold() for status in statuses if status]
        if not wanted:
            return []
        queryset = (
            self._scope_queryset()
            .annotate(status_key=Lower(Trim("lead_status")))
            .filter(status_key__in=wanted)
        )
        return self._recompute_queryset(queryset)

    # ----------------------------------------------------------------- alerts

    def get_due(self, as_of: datetime, limit: int = 500) -> list[DueLead]:
        rows = (
            DjangoLeadModel.objects.filter(
                company_id=self._company_id,
                is_deleted=False,
                is_converted=False,
                next_action_due_at__lte=as_of,
            )
            .filter(
                Q(next_action_notified_for__isnull=True)
                | Q(next_action_notified_for__lt=F("next_action_due_at"))
            )
            .order_by("next_action_due_at")
            .values("id", "owner_id", "name", "next_action_due_at")[:limit]
        )
        return [
            DueLead(
                lead_id=row["id"],
                owner_id=row["owner_id"],
                name=row["name"],
                due_at=row["next_action_due_at"],
            )
            for row in rows
        ]

    def mark_notified(self, items: Sequence[tuple[UUID, datetime]]) -> int:
        updated = 0
        for lead_id, due_at in items:
            # Compare-and-set: if the deadline moved meanwhile, nothing is
            # written and the new deadline stays un-notified.
            updated += DjangoLeadModel.objects.filter(
                pk=lead_id, company_id=self._company_id, next_action_due_at=due_at
            ).update(next_action_notified_for=due_at)
        return updated

    def mark_overdue_as_notified(
        self, as_of: datetime, lead_ids: Iterable[UUID] | None = None
    ) -> int:
        queryset = DjangoLeadModel.objects.filter(
            company_id=self._company_id, next_action_due_at__lte=as_of
        )
        if lead_ids is not None:
            queryset = queryset.filter(pk__in=list(lead_ids))
        return queryset.update(next_action_notified_for=F("next_action_due_at"))
