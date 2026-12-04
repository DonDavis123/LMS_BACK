"""Keep ``next_action_due_at`` fresh when a lead, task or call changes.

Same idea as ``count_cache_invalidation``: ``save()`` / ``delete()`` send the
signals handled here. ``bulk_create``, ``bulk_update`` and ``QuerySet.update()``
send none, so those code paths call ``recompute`` themselves. The repository
writes with ``.update()``, which does not re-trigger these receivers.

A failure here is logged and swallowed: a notification-side problem must never
break saving a lead, task or call.
"""

import logging

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from src.modules.calls.infrastructure.persistence.models import DjangoCallModel
from src.modules.tasks.infrastructure.persistence.models import DjangoTaskModel

from .django_lead_attention_repository import DjangoLeadAttentionRepository
from .django_lead_model import DjangoLeadModel

logger = logging.getLogger(__name__)


def _recompute(company_id, lead_id) -> None:
    if company_id is None or lead_id is None:
        return
    try:
        DjangoLeadAttentionRepository(company_id=company_id).recompute([lead_id])
    except Exception:
        logger.exception("Could not recompute next action for lead %s", lead_id)


@receiver(post_save, sender=DjangoLeadModel, dispatch_uid="lead_attention_lead_saved")
def recompute_on_lead_saved(sender, instance, **kwargs):
    _recompute(getattr(instance, "company_id", None), instance.pk)


@receiver(post_save, sender=DjangoTaskModel, dispatch_uid="lead_attention_task_saved")
@receiver(post_delete, sender=DjangoTaskModel, dispatch_uid="lead_attention_task_deleted")
def recompute_on_task_change(sender, instance, **kwargs):
    _recompute(getattr(instance, "company_id", None), getattr(instance, "lead_id", None))


@receiver(post_save, sender=DjangoCallModel, dispatch_uid="lead_attention_call_saved")
@receiver(post_delete, sender=DjangoCallModel, dispatch_uid="lead_attention_call_deleted")
def recompute_on_call_change(sender, instance, **kwargs):
    _recompute(getattr(instance, "company_id", None), getattr(instance, "lead_id", None))
