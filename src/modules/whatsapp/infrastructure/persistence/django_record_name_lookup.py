from collections.abc import Iterable
from uuid import UUID

from src.modules.accounts.infrastructure.persistence.django_account_model import (
    DjangoAccountModel,
)
from src.modules.contacts.infrastructure.persistence.django_contact_model import (
    DjangoContactModel,
)
from src.modules.leads.infrastructure.persistence.django_lead_model import (
    DjangoLeadModel,
)
from src.modules.shared.application.dto.contact_point_match import (
    RECORD_ACCOUNT,
    RECORD_CONTACT,
    RECORD_LEAD,
)
from src.modules.whatsapp.application.interfaces.record_name_lookup import (
    RecordNameLookup,
)

_SOURCES = {
    RECORD_LEAD: (DjangoLeadModel, "name"),
    RECORD_CONTACT: (DjangoContactModel, "name"),
    RECORD_ACCOUNT: (DjangoAccountModel, "account_name"),
}


class DjangoRecordNameLookup(RecordNameLookup):
    def __init__(self, *, company_id: UUID):
        if company_id is None:
            raise ValueError("company_id is required.")
        self._company_id = company_id

    def names(self, refs: Iterable[tuple[str, UUID]]) -> dict[tuple[str, UUID], str]:
        wanted: dict[str, set[UUID]] = {}
        for record_type, record_id in refs:
            if record_type in _SOURCES and record_id is not None:
                wanted.setdefault(record_type, set()).add(record_id)

        found: dict[tuple[str, UUID], str] = {}
        for record_type, ids in wanted.items():
            model, column = _SOURCES[record_type]
            # One query per record type, pinned to this company.
            rows = model.objects.filter(
                company_id=self._company_id, id__in=list(ids)
            ).values_list("id", column)
            for record_id, name in rows:
                found[(record_type, record_id)] = name or ""
        return found
