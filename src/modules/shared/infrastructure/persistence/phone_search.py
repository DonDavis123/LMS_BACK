"""Phone-number matching for the list / global search box.

Phones are stored as typed (``+91 98765-43210``, ``(022) 2345 6789`` ...), so a
plain ``icontains`` misses a search typed as digits only. A search that looks
like a phone number is therefore compared both as typed and digits-only
against the stored value with its formatting characters stripped.
"""

import re

from django.db.models import F, Func, Q, QuerySet, Value

MIN_PHONE_SEARCH_DIGITS = 3
_PHONE_LIKE = re.compile(r"^[+\d\s().\-]+$")
_NON_DIGIT = re.compile(r"\D")


class _StripNonDigits(Func):
    """``regexp_replace(column, '[^0-9]', '', 'g')`` (PostgreSQL)."""

    function = "regexp_replace"

    def __init__(self, expression):
        super().__init__(
            expression,
            Value(r"[^0-9]"),
            Value(""),
            Value("g"),
        )


def phone_search_digits(search: str | None) -> str | None:
    """The digits of ``search`` when it looks like a phone number, else ``None``."""
    text = (search or "").strip()
    if not text or not _PHONE_LIKE.match(text):
        return None
    digits = _NON_DIGIT.sub("", text)
    if len(digits) < MIN_PHONE_SEARCH_DIGITS:
        return None
    return digits


def filter_by_search(
    queryset: QuerySet,
    search: str,
    text_q: Q,
    phone_fields: tuple[str, ...],
) -> QuerySet:
    """Filter ``queryset`` by ``text_q`` OR, for a phone-like search, any of
    ``phone_fields``."""
    digits = phone_search_digits(search)
    if digits is None:
        return queryset.filter(text_q)

    condition = text_q
    aliases = {}
    for field in phone_fields:
        alias = f"_digits_{field}"
        aliases[alias] = _StripNonDigits(F(field))
        condition |= Q(**{f"{field}__icontains": search})
        condition |= Q(**{f"{alias}__contains": digits})
    return queryset.alias(**aliases).filter(condition)
