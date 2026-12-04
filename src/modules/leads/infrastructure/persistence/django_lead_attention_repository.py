from collections import defaultdict
from datetime import datetime
from typing import Iterable, Sequence
from uuid import UUID

from django.conf import settings
from django.db.models import F, Q
from django.utils import timezone

from src.modules.calls.domain.enums.call_status import CallStatus
from src.modules.calls.infrastructure.persistence.models import DjangoCallModel
from src.modules.leads.application.dto.lead_attention import DueLead
from src.modules.leads.application.interfaces.lead_attention_repository import (
    LeadAttentionRepository,
)
from src.modules.leads.domain.services.lead_attention_policy import (
    LeadAttentionInput,
    compute_next_action_due_at,
)
from src.modules.tasks.domain.enums.task_status import TaskStatus
from src.modules.tasks.infrastructure.persistence.models import DjangoTaskModel

from .django_lead_model import DjangoLeadModel


class DjangoLeadAttentionRepository(LeadAttentionRepository):
    CHUNK_SIZE = 500

    def __init__(self, *, company_id: UUID):
        if company_id is None:
            raise ValueError("company_id is required.")
        self._company_id = company_id

    def recompute(self, lead_ids: Iterable[UUID]) -> int:
        ids = list(dict.fromkeys(lead_ids))
        changed = 0
        for start in range(0, len(ids), self.CHUNK_SIZE):
            changed += self._recompute_chunk(ids[start : start + self.CHUNK_SIZE])
        return changed

    def _recompute_chunk(self, ids: list[UUID]) -> int:
        # Exactly 3 queries per chunk: leads, tasks, calls.
        leads = list(
            DjangoLeadModel.objects.filter(company_id=self._company_id, pk__in=ids)
            .values(
                "id",
                "created_at",
                "lead_status",
                "is_deleted",
                "is_converted",
                "next_action_due_at",
            )
        )
        if not leads:
            return 0

        open_tasks: dict[UUID, list] = defaultdict(list)
        done_tasks: set[UUID] = set()
        for lead_id, due_date, status in DjangoTaskModel.objects.filter(
            company_id=self._company_id, lead_id__in=ids, is_deleted=False
        ).values_list("lead_id", "due_date", "status"):
            if status == TaskStatus.COMPLETED.value:
                done_tasks.add(lead_id)
            elif due_date is not None:
                open_tasks[lead_id].append(due_date)

        pending_calls: dict[UUID, list] = defaultdict(list)
        done_calls: set[UUID] = set()
        pending_statuses = {CallStatus.PLANNED.value, CallStatus.MISSED.value}
        for lead_id, start_time, status in DjangoCallModel.objects.filter(
            company_id=self._company_id, lead_id__in=ids, is_deleted=False
        ).values_list("lead_id", "call_start_time", "status"):
            if status == CallStatus.COMPLETED.value:
                done_calls.add(lead_id)
            elif status in pending_statuses:
                pending_calls[lead_id].append(start_time)

        tz = timezone.get_current_timezone()
        default_hours = getattr(settings, "LEAD_NO_ACTION_DEFAULT_HOURS", 24)
        changed = 0
        for row in leads:
            lead_id = row["id"]
            due_at = compute_next_action_due_at(
                LeadAttentionInput(
                    created_at=row["created_at"],
                    lead_status=row["lead_status"],
                    is_deleted=row["is_deleted"],
                    is_converted=row["is_converted"],
                    open_task_due_dates=open_tasks.get(lead_id, ()),
                    pending_call_times=pending_calls.get(lead_id, ()),
                    has_completed_action=lead_id in done_tasks or lead_id in done_calls,
                ),
                tz=tz,
                default_hours=default_hours,
            )
            if due_at == row["next_action_due_at"]:
                continue
            # .update(), never .save(): no signal, so no recompute loop.
            # next_action_notified_for is left alone so a changed deadline
            # re-arms the alert by comparison.
            changed += DjangoLeadModel.objects.filter(
                pk=lead_id, company_id=self._company_id
            ).update(next_action_due_at=due_at)
        return changed

    def recompute_all(self) -> int:
        # Open leads, plus leads that still hold a deadline (e.g. just closed)
        # so that deadline gets cleared.
        queryset = DjangoLeadModel.objects.filter(company_id=self._company_id).filter(
            Q(is_deleted=False, is_converted=False)
            | Q(next_action_due_at__isnull=False)
        )
        changed = 0
        chunk: list[UUID] = []
        for lead_id in queryset.order_by("id").values_list("id", flat=True).iterator(
            chunk_size=self.CHUNK_SIZE
        ):
            chunk.append(lead_id)
            if len(chunk) >= self.CHUNK_SIZE:
                changed += self.recompute(chunk)
                chunk = []
        if chunk:
            changed += self.recompute(chunk)
        return changed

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

    def mark_overdue_as_notified(self, as_of: datetime) -> int:
        return DjangoLeadModel.objects.filter(
            company_id=self._company_id, next_action_due_at__lte=as_of
        ).update(next_action_notified_for=F("next_action_due_at"))
