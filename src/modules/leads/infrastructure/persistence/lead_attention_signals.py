"""Keep ``next_action_due_at`` fresh when a lead, task or call changes.

Same idea as ``count_cache_invalidation``: ``save()`` / ``delete()`` send the
signals handled here. ``bulk_create``, ``bulk_update`` and ``QuerySet.update()``
send none, so those code paths call ``recompute`` themselves. The repository
writes with ``.update()``, which does not re-trigger these receivers.

A failure here is logged and swallowed: a notification-side problem must never
break saving a lead, task or call.
"""

import logging

from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from src.modules.calls.infrastructure.persistence.models import DjangoCallModel
from src.modules.tasks.infrastructure.persistence.models import DjangoTaskModel
from src.modules.timeline.infrastructure.signals import timeline_event_recorded

from .django_lead_attention_repository import DjangoLeadAttentionRepository
from .django_lead_model import DjangoLeadModel

logger = logging.getLogger(__name__)


def _recompute(company_id, lead_ids) -> None:
    ids = [lead_id for lead_id in lead_ids if lead_id is not None]
    if company_id is None or not ids:
        return
    try:
        # A savepoint: a database error here must not poison the caller's
        # transaction (the original save keeps working).
        with transaction.atomic():
            DjangoLeadAttentionRepository(company_id=company_id).recompute(ids)
    except Exception:
        logger.exception("Could not recompute next action for leads %s", ids)


@receiver(post_save, sender=DjangoLeadModel, dispatch_uid="lead_attention_lead_saved")
def recompute_on_lead_saved(sender, instance, **kwargs):
    _recompute(getattr(instance, "company_id", None), [instance.pk])


@receiver(post_save, sender=DjangoTaskModel, dispatch_uid="lead_attention_task_saved")
@receiver(post_delete, sender=DjangoTaskModel, dispatch_uid="lead_attention_task_deleted")
def recompute_on_task_change(sender, instance, **kwargs):
    _recompute(
        getattr(instance, "company_id", None), [getattr(instance, "lead_id", None)]
    )


@receiver(post_save, sender=DjangoCallModel, dispatch_uid="lead_attention_call_saved")
@receiver(post_delete, sender=DjangoCallModel, dispatch_uid="lead_attention_call_deleted")
def recompute_on_call_change(sender, instance, **kwargs):
    _recompute(
        getattr(instance, "company_id", None), [getattr(instance, "lead_id", None)]
    )


# Timeline events that can count as an action on a lead (an email, or a status
# change; LEAD_UPDATED is filtered by the repository on its metadata).
_ACTION_EVENT_TYPES = {"EMAIL_COMPOSED", "LEAD_STATUS_CHANGED", "LEAD_UPDATED"}


@receiver(timeline_event_recorded, dispatch_uid="lead_attention_timeline_recorded")
def recompute_on_timeline_event(sender, event_type=None, company_id=None, targets=(), **kwargs):
    if event_type not in _ACTION_EVENT_TYPES:
        return
    _recompute(
        company_id,
        [entity_id for entity_type, entity_id in targets if entity_type == "LEAD"],
    )
