"""Row-level visibility for restricted roles (Relationship Manager).

A restricted user sees:

* leads they own and contacts they own;
* every company (account) of their company, read-only;
* deals they own or created, or that are linked to one of their leads,
  contacts or accounts (the accounts they own, or that one of their
  contacts belongs to);
* tasks, meetings and calls that belong to them (owner / assignee / host /
  creator / participant) **or** that are linked to one of their leads or
  contacts.

Every filter here is built with ``id__in`` / ``..._id__in`` sub-queries, never
with joins, so the result can still be used with ``select_for_update()`` and
``update_or_create()`` (PostgreSQL refuses ``FOR UPDATE`` on the nullable side
of an outer join).

The repositories call these helpers from ``_base_queryset()`` when they were
built with ``visible_to_user_id``; a repository built without it is unchanged.
"""

from uuid import UUID

from django.db.models import Q

from src.modules.accounts.infrastructure.persistence.django_account_model import (
    DjangoAccountModel,
)
from src.modules.contacts.infrastructure.persistence.django_contact_model import (
    DjangoContactModel,
)
from src.modules.leads.infrastructure.persistence.django_lead_model import (
    DjangoLeadModel,
)
from src.modules.meetings.infrastructure.persistence.models import (
    DjangoMeetingParticipantModel,
    DjangoMeetingRelatedRecordModel,
)


def scope_cache_parts(visible_to_user_id: UUID | None) -> dict:
    """Extra part for ``count_cache.build_filter_parts``.

    Cached list totals are keyed by company, so a limited list must carry its
    user in the key or it would share (and leak) the company-wide total.
    Empty for an unlimited repository, so existing cache keys do not change.
    """
    if visible_to_user_id is None:
        return {}
    return {"visible_to": str(visible_to_user_id)}


def _owned_leads(company_id: UUID, user_id: UUID):
    return DjangoLeadModel.objects.filter(
        company_id=company_id,
        owner_id=user_id,
    ).values("id")


def _owned_contacts(company_id: UUID, user_id: UUID):
    return DjangoContactModel.objects.filter(
        company_id=company_id,
        contact_owner_id=user_id,
    ).values("id")


def _related_accounts(company_id: UUID, user_id: UUID):
    """Accounts the user owns, plus the accounts of the contacts they own."""
    owned = DjangoAccountModel.objects.filter(
        company_id=company_id,
        account_owner_id=user_id,
    ).values("id")
    of_contacts = DjangoContactModel.objects.filter(
        company_id=company_id,
        contact_owner_id=user_id,
        account_id__isnull=False,
    ).values("account_id")
    return Q(id__in=owned) | Q(id__in=of_contacts)


def lead_visibility(company_id: UUID, user_id: UUID) -> Q:
    return Q(owner_id=user_id)


def contact_visibility(company_id: UUID, user_id: UUID) -> Q:
    return Q(contact_owner_id=user_id)


def task_visibility(company_id: UUID, user_id: UUID) -> Q:
    return (
        Q(owner_id=user_id)
        | Q(assigned_to_id=user_id)
        | Q(created_by_id=user_id)
        | Q(lead_id__in=_owned_leads(company_id, user_id))
        | Q(contact_id__in=_owned_contacts(company_id, user_id))
    )


def call_visibility(company_id: UUID, user_id: UUID) -> Q:
    return (
        Q(owner_id=user_id)
        | Q(created_by_id=user_id)
        | Q(lead_id__in=_owned_leads(company_id, user_id))
        | Q(contact_id__in=_owned_contacts(company_id, user_id))
    )


def meeting_visibility(company_id: UUID, user_id: UUID) -> Q:
    leads = _owned_leads(company_id, user_id)
    contacts = _owned_contacts(company_id, user_id)

    related_meeting_ids = DjangoMeetingRelatedRecordModel.objects.filter(
        Q(lead_id__in=leads) | Q(contact_id__in=contacts)
    ).values("meeting_id")

    participant_meeting_ids = DjangoMeetingParticipantModel.objects.filter(
        Q(user_id=user_id)
        | Q(lead_id__in=leads)
        | Q(contact_id__in=contacts)
    ).values("meeting_id")

    return (
        Q(host_id=user_id)
        | Q(created_by_id=user_id)
        | Q(id__in=related_meeting_ids)
        | Q(id__in=participant_meeting_ids)
    )


def account_visibility(company_id: UUID, user_id: UUID) -> Q:
    """Companies (accounts) are visible to a restricted user in full.

    Only what hangs off a company (its contacts, tasks, calls, deals) is
    narrowed to the user's own records.
    """
    return Q()


def deal_visibility(company_id: UUID, user_id: UUID) -> Q:
    """Deals the user owns / created, or linked to their leads, contacts
    or accounts."""
    accounts = DjangoAccountModel.objects.filter(
        _related_accounts(company_id, user_id),
        company_id=company_id,
    ).values("id")

    return (
        Q(owner_id=user_id)
        | Q(created_by_id=user_id)
        | Q(source_lead_id__in=_owned_leads(company_id, user_id))
        | Q(contact_id__in=_owned_contacts(company_id, user_id))
        | Q(account_id__in=accounts)
    )
