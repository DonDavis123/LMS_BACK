from uuid import UUID

from django.conf import settings


def company_may_use_keywords(company_id: UUID | str) -> bool:
    """Is this company allowed to use the (global) faigen key?

    With FAIGEN_COMPANY_ID set, only that company is. With it empty every
    company is, which is only safe while the LMS has a single company. A value
    that is not a UUID matches nobody (it fails closed).
    """
    allowed = str(getattr(settings, "FAIGEN_COMPANY_ID", "") or "").strip().lower()
    if not allowed:
        return True
    return str(company_id).strip().lower() == allowed
