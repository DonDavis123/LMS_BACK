from datetime import date, datetime, time, timedelta
from uuid import UUID

from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from src.modules.calls.infrastructure.persistence.models import DjangoCallModel
from src.modules.accounts.infrastructure.persistence.django_account_model import (
    DjangoAccountModel,
)
from src.modules.contacts.infrastructure.persistence.django_contact_model import (
    DjangoContactModel,
)
from src.modules.tasks.infrastructure.persistence.models import DjangoTaskModel
from src.modules.shared.application.dto.list_query import FilterCondition, ListQuery, PaginatedResult
from src.modules.shared.infrastructure.caching import count_cache
from src.modules.shared.infrastructure.persistence.phone_search import (
    filter_by_search,
)
from src.modules.shared.infrastructure.persistence.ordering import (
    SortableField,
    apply_ordering,
)
from src.modules.shared.infrastructure.persistence.record_visibility import (
    lead_visibility,
    scope_cache_parts,
)

from src.modules.leads.application.interfaces.lead_repository import (
    LeadRepository,
)
from src.modules.leads.domain.entities.lead import Lead
from src.modules.leads.domain.entities.option_text import option_text

from src.modules.timeline.infrastructure.persistence.models import TimelineEventTarget

from .django_lead_attention_repository import (
    DjangoLeadAttentionRepository,
    action_event_q,
)
from .django_lead_model import DjangoLeadModel


# A lead with this status is finished with: it is kept out of the lead list
# unless the list is explicitly filtered on the status "Closed".
CLOSED_STATUS = "Closed"


def _filter_selects_closed(filters: tuple[FilterCondition, ...]) -> bool:
    """True when a Lead Status filter positively picks the "Closed" status."""
    for condition in filters:
        if condition.field != "lead_status":
            continue
        if condition.operator == "equals":
            values = [condition.value]
        elif condition.operator == "in" and isinstance(condition.value, list):
            values = condition.value
        else:
            # not_equals / not_in never bring closed leads back.
            continue
        if any(
            isinstance(v, str) and v.strip().casefold() == CLOSED_STATUS.casefold()
            for v in values
        ):
            return True
    return False


class DjangoLeadRepository(LeadRepository):

    SORTABLE_FIELDS = {
        "name": SortableField("name", is_text=True),
        "company_name": SortableField("company_name", is_text=True),
        "email": SortableField("email", is_text=True),
        "phone": SortableField("phone", is_text=True),
        "lead_source": SortableField("lead_source", is_text=True),
        "lead_status": SortableField("lead_status", is_text=True),
        "owner": SortableField("owner__name", is_text=True),
        "created_at": SortableField("created_at"),
        "next_action_due_at": SortableField("next_action_due_at"),
    }

    # Columns the lead list reads. Everything else (address, description,
    # website, ...) stays in the database for list requests.
    LIST_COLUMNS = (
        "id",
        "name",
        "company_name",
        "email",
        "phone",
        "mobile_number",
        "lead_source",
        "lead_status",
        "owner",
        "owner__name",
        "is_deleted",
        "is_converted",
        "created_at",
        "updated_at",
        "name_pending",
        "next_action_due_at",
    )

    def __init__(self, *, company_id: UUID, visible_to_user_id: UUID | None = None):
        if company_id is None:
            raise ValueError("company_id is required.")
        self._company_id = company_id
        # Set for restricted roles (Relationship Manager): only their leads.
        self._visible_to_user_id = visible_to_user_id

    def _scope_cache_parts(self) -> dict:
        return scope_cache_parts(self._visible_to_user_id)

    def _base_queryset(self):
        queryset = DjangoLeadModel.objects.filter(company_id=self._company_id)
        if self._visible_to_user_id is not None:
            queryset = queryset.filter(
                lead_visibility(self._company_id, self._visible_to_user_id)
            )
        return queryset

    def save(self, lead: Lead) -> Lead:
        model, created = self._base_queryset().update_or_create(
            id=lead.id,
            defaults={
                # Always the repository's own company, never the entity's.
                "company_id": self._company_id,

                # Basic information
                "name": lead.name,
                "title": lead.title,
                "company_name": lead.company_name,
                "email": lead.email,
                "mobile_number": lead.mobile_number,
                "phone": lead.phone,

                # Lead information
                "lead_source": option_text(lead.lead_source),
                "lead_status": option_text(lead.lead_status),
                "industry": option_text(lead.industry),
                "rating": option_text(lead.rating),

                # Business information
                "website": lead.website,
                "number_of_employees": lead.number_of_employees,
                "annual_revenue": lead.annual_revenue,

                # Ownership
                "owner_id": lead.owner_id,

                # Address
                "address": lead.address,
                "city": lead.city,
                "state": lead.state,
                "country": lead.country,
                "postal_code": lead.postal_code,

                # Additional information
                "description": lead.description,
                "whatsapp_conversation_id": lead.whatsapp_conversation_id,
                "first_contacted_at": lead.first_contacted_at,
                "name_pending": lead.name_pending,

                # Backend controlled lifecycle
                "is_deleted": lead.is_deleted,
                "is_converted": lead.is_converted,
            },
        )

        return self._to_domain(model)

    def set_status_follow_up(
        self,
        lead_id: UUID,
        *,
        note: str | None,
        due_at: datetime | None,
        set_at: datetime | None,
    ) -> None:
        # .update(), never .save(): the attention fields are not part of save().
        updated = self._base_queryset().filter(id=lead_id).update(
            status_follow_up_note=note,
            status_follow_up_due_at=due_at,
            status_follow_up_set_at=set_at,
        )
        if updated:
            DjangoLeadAttentionRepository(company_id=self._company_id).recompute(
                [lead_id]
            )

    def bulk_set_status_follow_up(
        self,
        due_by_lead: dict[UUID, datetime | None],
        *,
        set_at: datetime,
    ) -> int:
        # Leads are grouped by date so a whole import batch is one UPDATE.
        by_due: dict[datetime | None, list[UUID]] = {}
        for lead_id, due_at in due_by_lead.items():
            by_due.setdefault(due_at, []).append(lead_id)

        touched: list[UUID] = []
        for due_at, ids in by_due.items():
            # .update(), never .save(): the attention fields are not part of save().
            matched = list(
                self._base_queryset().filter(id__in=ids).values_list("id", flat=True)
            )
            if not matched:
                continue
            self._base_queryset().filter(id__in=matched).update(
                status_follow_up_note=None,
                status_follow_up_due_at=due_at,
                status_follow_up_set_at=set_at if due_at else None,
            )
            touched.extend(matched)
        if touched:
            DjangoLeadAttentionRepository(company_id=self._company_id).recompute(touched)
        return len(touched)

    def get_by_id(self, lead_id: UUID) -> Lead | None:
        try:
            model = self._base_queryset().get(
                id=lead_id
            )
        except DjangoLeadModel.DoesNotExist:
            return None

        return self._to_domain(model)

    def get_by_id_with_owner(
        self,
        lead_id: UUID,
    ) -> tuple[Lead, str] | None:
        try:
            model = (
                self._base_queryset()
                .select_related("owner")
                .get(id=lead_id)
            )
        except DjangoLeadModel.DoesNotExist:
            return None

        return (
            self._to_domain(model),
            model.owner.name,
        )

    def get_by_email(self, email: str) -> Lead | None:
        email = (email or "").strip()
        if not email:
            return None
        model = (
            self._base_queryset()
            .filter(email__iexact=email, is_deleted=False)
            .order_by("-created_at")
            .first()
        )
        return self._to_domain(model) if model is not None else None

    def get_all(self) -> list[Lead]:
        models = self._base_queryset().filter(
            is_deleted=False,
            is_converted=False,
        )

        return [
            self._to_domain(model)
            for model in models
        ]

    def get_all_with_owner(
        self,
        query: ListQuery,
    ) -> PaginatedResult[tuple[Lead, str]]:
        # One query for the page: the owner's name comes from the join, and
        # only the columns the list shows are read (see LIST_COLUMNS).
        queryset = (
            self._base_queryset()
            .select_related("owner")
            .only(*self.LIST_COLUMNS)
            .filter(
                is_deleted=False,
                is_converted=False,
            )
        )

        if query.search:
            queryset = filter_by_search(
                queryset,
                query.search,
                Q(name__icontains=query.search)
                | Q(email__icontains=query.search)
                | Q(company_name__icontains=query.search),
                ("phone", "mobile_number"),
            )
        queryset = self._apply_filters(queryset, query.filters)
        # Closed leads only show up when the Lead Status filter asks for them.
        # The decision depends only on the filters, which are already part of
        # the cache key below.
        hide_closed = not _filter_selects_closed(query.filters)
        if hide_closed:
            queryset = queryset.exclude(lead_status__iexact=CLOSED_STATUS)
        # Every condition that narrows the queryset above is part of the cache key.
        if any(f.field in {"needs_action", "no_action"} for f in query.filters):
            # These depend on the clock and on task/call rows that do not bump
            # the leads cache version, so the count is never cached.
            total = queryset.count()
        else:
            total = count_cache.get_or_count(
                self._company_id,
                count_cache.LEADS,
                count_cache.build_filter_parts(
                    query.search,
                    query.filters,
                    **self._scope_cache_parts(),
                    is_deleted=False,
                    is_converted=False,
                    hide_closed=hide_closed,
                ),
                queryset.count,
            )
        queryset = apply_ordering(queryset, query, self.SORTABLE_FIELDS)

        offset = (query.page - 1) * query.page_size
        models = queryset[offset:offset + query.page_size]

        return PaginatedResult(
            results=[
                (
                    self._to_list_domain(model),
                    model.owner.name,
                )
                for model in models
            ],
            page=query.page,
            page_size=query.page_size,
            total=total,
        )

    @staticmethod
    def _apply_filters(queryset, filters: tuple[FilterCondition, ...]):
        text_fields = {
            "name": "name",
            "title": "title",
            "company_name": "company_name",
            "email": "email",
            "mobile_number": "mobile_number",
            "phone": "phone",
            "website": "website",
            "address": "address",
            "city": "city",
            "state": "state",
            "country": "country",
            "postal_code": "postal_code",
            "description": "description",
        }
        choice_fields = {
            "lead_source": "lead_source",
            "lead_status": "lead_status",
            "industry": "industry",
            "rating": "rating",
        }
        numeric_fields = {
            "number_of_employees": "number_of_employees",
            "annual_revenue": "annual_revenue",
        }
        datetime_fields = {
            "created_at": "created_at",
            "updated_at": "updated_at",
        }
        relationship_fields = {
            "owner": "owner_id",
        }
        boolean_fields = {
            "is_converted": "is_converted",
        }
        # Virtual fields: a Lead has no FK to Account/Contact, so these are
        # resolved through the same matching rules used by the conversion
        # check (see _apply_related_name_filter).
        related_name_fields = {"account_name", "contact_name"}
        # Virtual fields resolved from the stored deadline / task and call rows.
        attention_fields = {"needs_action", "no_action"}

        for condition in filters:
            field = condition.field
            operator = condition.operator
            value = condition.value

            if field in text_fields:
                queryset = DjangoLeadRepository._apply_text_filter(
                    queryset, text_fields[field], operator, value, field
                )
            elif field in choice_fields:
                queryset = DjangoLeadRepository._apply_choice_filter(
                    queryset, choice_fields[field], operator, value, field
                )
            elif field in numeric_fields:
                queryset = DjangoLeadRepository._apply_numeric_filter(
                    queryset, numeric_fields[field], operator, value, field
                )
            elif field in datetime_fields:
                queryset = DjangoLeadRepository._apply_datetime_filter(
                    queryset, datetime_fields[field], operator, value, field
                )
            elif field in relationship_fields:
                queryset = DjangoLeadRepository._apply_uuid_filter(
                    queryset, relationship_fields[field], operator, value, field
                )
            elif field in boolean_fields:
                queryset = DjangoLeadRepository._apply_boolean_filter(
                    queryset, boolean_fields[field], operator, value, field
                )
            elif field in attention_fields:
                queryset = DjangoLeadRepository._apply_attention_filter(
                    queryset, operator, value, field
                )
            elif field in related_name_fields:
                queryset = DjangoLeadRepository._apply_related_name_filter(
                    queryset, operator, value, field
                )
            else:
                raise ValueError(f"Filtering is not supported for field '{field}'.")

        return queryset

    @staticmethod
    def _require_string(value, field):
        if not isinstance(value, str):
            raise ValueError(f"Value for '{field}' must be a string.")
        if not value:
            raise ValueError(f"Value for '{field}' cannot be empty.")
        return value

    @staticmethod
    def _apply_text_filter(queryset, db_field, operator, value, field):
        value = DjangoLeadRepository._require_string(value, field)
        lookups = {
            "contains": "icontains",
            "equals": "iexact",
            "starts_with": "istartswith",
            "ends_with": "iendswith",
        }
        if operator in lookups:
            return queryset.filter(**{f"{db_field}__{lookups[operator]}": value})
        if operator in {"not_contains", "not_equals"}:
            lookup = "icontains" if operator == "not_contains" else "iexact"
            return queryset.exclude(**{f"{db_field}__{lookup}": value})
        raise ValueError(f"Operator '{operator}' is not supported for text field '{field}'.")

    @staticmethod
    def _apply_choice_filter(queryset, db_field, operator, value, field):
        # Options are editable per company, so there is no fixed list to check
        # against. Filtering on a value nobody uses simply matches nothing.
        if operator in {"equals", "not_equals"}:
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"Invalid value for choice field '{field}'.")
            lookup = {db_field: value}
            return queryset.filter(**lookup) if operator == "equals" else queryset.exclude(**lookup)
        if operator in {"in", "not_in"}:
            if (
                not isinstance(value, list)
                or not value
                or any(not isinstance(v, str) or not v.strip() for v in value)
            ):
                raise ValueError(f"Value for '{field}' must be a non-empty list of valid choices.")
            lookup = {f"{db_field}__in": value}
            return queryset.filter(**lookup) if operator == "in" else queryset.exclude(**lookup)
        raise ValueError(f"Operator '{operator}' is not supported for choice field '{field}'.")

    @staticmethod
    def _apply_numeric_filter(queryset, db_field, operator, value, field):
        if operator not in {"equals", "not_equals", "in", "not_in", "before", "after"}:
            raise ValueError(f"Operator '{operator}' is not supported for numeric field '{field}'.")
        if operator in {"in", "not_in"}:
            if not isinstance(value, list) or not value:
                raise ValueError(f"Value for '{field}' must be a non-empty list.")
            values = [DjangoLeadRepository._to_number(v, field) for v in value]
            lookup = {f"{db_field}__in": values}
        else:
            number = DjangoLeadRepository._to_number(value, field)
            lookup = {db_field: number}
        if operator == "equals":
            return queryset.filter(**lookup)
        if operator == "not_equals":
            return queryset.exclude(**lookup)
        if operator == "in":
            return queryset.filter(**lookup)
        if operator == "not_in":
            return queryset.exclude(**lookup)
        lookup = {f"{db_field}__gte" if operator == "after" else f"{db_field}__lte": number}
        return queryset.filter(**lookup)

    @staticmethod
    def _to_number(value, field):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"Value for '{field}' must be numeric.")
        return value

    @staticmethod
    def _apply_datetime_filter(queryset, db_field, operator, value, field):
        """
        Date-only values ("YYYY-MM-DD") are treated as whole calendar days in
        the project's configured time zone; full ISO datetimes are treated as
        exact instants. Ranges are inclusive of both ends, so "on/before" and
        "between" include every record on the last day.
        """
        parse = DjangoLeadRepository._parse_datetime

        if operator == "between":
            if not isinstance(value, dict) or "from" not in value or "to" not in value:
                raise ValueError(f"Value for '{field}' must contain 'from' and 'to'.")
            start, _ = parse(value["from"], field)
            end, end_is_day = parse(value["to"], field)
            if end_is_day:
                end = DjangoLeadRepository._next_day_start(end)
            if start > end or (end_is_day and start == end):
                raise ValueError(f"'from' must not be after 'to' for '{field}'.")
            upper = f"{db_field}__lt" if end_is_day else f"{db_field}__lte"
            return queryset.filter(**{f"{db_field}__gte": start, upper: end})

        parsed, is_day = parse(value, field)
        if operator == "equals":
            if is_day:
                return queryset.filter(**{
                    f"{db_field}__gte": parsed,
                    f"{db_field}__lt": DjangoLeadRepository._next_day_start(parsed),
                })
            return queryset.filter(**{db_field: parsed})
        if operator == "after":
            return queryset.filter(**{f"{db_field}__gte": parsed})
        if operator == "before":
            if is_day:
                return queryset.filter(
                    **{f"{db_field}__lt": DjangoLeadRepository._next_day_start(parsed)}
                )
            return queryset.filter(**{f"{db_field}__lte": parsed})
        raise ValueError(f"Operator '{operator}' is not supported for date/datetime field '{field}'.")

    @staticmethod
    def _next_day_start(day_start: datetime) -> datetime:
        next_day = day_start.astimezone(timezone.get_current_timezone()).date() + timedelta(days=1)
        return timezone.make_aware(datetime.combine(next_day, time.min))

    @staticmethod
    def _parse_datetime(value, field) -> tuple[datetime, bool]:
        """Returns (timezone-aware datetime, is_date_only)."""
        if not isinstance(value, str):
            raise ValueError(f"Value for '{field}' must be an ISO date/datetime string.")
        try:
            day = date.fromisoformat(value)
        except ValueError:
            pass
        else:
            return timezone.make_aware(datetime.combine(day, time.min)), True
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            raise ValueError(f"Invalid date/datetime value for '{field}'.")
        if timezone.is_naive(parsed):
            parsed = timezone.make_aware(parsed)
        return parsed, False

    @staticmethod
    def _apply_related_name_filter(queryset, operator, value, field):
        """
        Filters leads by the name of an existing, non-deleted Account/Contact
        that the lead corresponds to. A Lead stores no FK to either, so the
        correspondence uses the same rules as the conversion check:
          - Account: account_name equals the lead's company_name (iexact)
          - Contact: name equals lead name, or email / phone / mobile equal
            the lead's (blank values never match).
        Uses correlated EXISTS subqueries: one SQL query, no N+1, leads with
        no company / no match are handled by the (NOT) EXISTS semantics.
        """
        value = DjangoLeadRepository._require_string(value, field)
        lookups = {
            "contains": "icontains",
            "not_contains": "icontains",
            "equals": "iexact",
            "not_equals": "iexact",
            "starts_with": "istartswith",
            "ends_with": "iendswith",
        }
        if operator not in lookups:
            raise ValueError(f"Operator '{operator}' is not supported for field '{field}'.")
        lookup = lookups[operator]

        if field == "account_name":
            related = DjangoAccountModel.objects.filter(
                company_id=OuterRef("company_id"),
                is_deleted=False,
                account_name__iexact=OuterRef("company_name"),
            ).filter(**{f"account_name__{lookup}": value})
        else:
            corresponds = (
                Q(name__iexact=OuterRef("name"))
                | (Q(email__iexact=OuterRef("email")) & ~Q(email=""))
                | (Q(phone=OuterRef("phone")) & ~Q(phone=""))
                | (Q(mobile=OuterRef("mobile_number")) & ~Q(mobile=""))
            )
            related = DjangoContactModel.objects.filter(
                corresponds,
                company_id=OuterRef("company_id"),
                is_deleted=False,
            ).filter(**{f"name__{lookup}": value})

        if operator in {"not_contains", "not_equals"}:
            return queryset.filter(~Exists(related))
        return queryset.filter(Exists(related))

    @staticmethod
    def _apply_uuid_filter(queryset, db_field, operator, value, field):
        def parse_uuid(item):
            try:
                return UUID(str(item))
            except (ValueError, AttributeError):
                raise ValueError(f"Invalid UUID value for '{field}'.")

        if operator in {"equals", "not_equals"}:
            parsed = parse_uuid(value)
            lookup = {db_field: parsed}
            return queryset.filter(**lookup) if operator == "equals" else queryset.exclude(**lookup)
        if operator in {"in", "not_in"}:
            if not isinstance(value, list) or not value:
                raise ValueError(f"Value for '{field}' must be a non-empty list.")
            values = [parse_uuid(v) for v in value]
            lookup = {f"{db_field}__in": values}
            return queryset.filter(**lookup) if operator == "in" else queryset.exclude(**lookup)
        raise ValueError(f"Operator '{operator}' is not supported for relationship field '{field}'.")

    @staticmethod
    def _apply_attention_filter(queryset, operator, value, field):
        if operator != "equals" or not isinstance(value, bool):
            raise ValueError(f"Value for boolean field '{field}' must be true or false.")
        if field == "needs_action":
            now = timezone.now()
            if value:
                return queryset.filter(next_action_due_at__lte=now)
            return queryset.filter(
                Q(next_action_due_at__isnull=True) | Q(next_action_due_at__gt=now)
            )
        has_task = Exists(
            DjangoTaskModel.objects.filter(lead_id=OuterRef("pk"), is_deleted=False)
        )
        has_call = Exists(
            DjangoCallModel.objects.filter(lead_id=OuterRef("pk"), is_deleted=False)
        )
        # An email or a status change also counts as an action, so a lead
        # leaves "No activity" as soon as any follow-up has been taken.
        has_action_event = Exists(
            TimelineEventTarget.objects.filter(
                entity_type="LEAD",
                entity_id=OuterRef("pk"),
                is_deleted=False,
                event__is_deleted=False,
            ).filter(action_event_q())
        )
        if value:
            return queryset.filter(~has_task & ~has_call & ~has_action_event)
        return queryset.filter(has_task | has_call | has_action_event)

    @staticmethod
    def _apply_boolean_filter(queryset, db_field, operator, value, field):
        if operator not in {"equals", "not_equals"} or not isinstance(value, bool):
            raise ValueError(f"Value for boolean field '{field}' must be true or false.")
        lookup = {db_field: value}
        return queryset.filter(**lookup) if operator == "equals" else queryset.exclude(**lookup)

    # Columns a lead import may write to an existing lead. Owner is allowed
    # here; the import only asks for it when the user chose to change owners.
    IMPORT_UPDATE_FIELDS = frozenset({
        "name", "title", "company_name", "email", "mobile_number", "phone",
        "lead_source", "lead_status", "industry", "rating", "website",
        "number_of_employees", "annual_revenue", "owner_id", "address", "city",
        "state", "country", "postal_code", "description",
    })

    IMPORT_BATCH_SIZE = 500

    def bulk_create_for_import(self, leads: list[Lead], import_job_id: UUID) -> int:
        if not leads:
            return 0
        models = [
            DjangoLeadModel(
                id=lead.id,
                # Always the repository's own company, never the entity's.
                company_id=self._company_id,
                import_job_id=import_job_id,
                name=lead.name,
                title=lead.title,
                company_name=lead.company_name,
                email=lead.email,
                mobile_number=lead.mobile_number,
                phone=lead.phone,
                lead_source=option_text(lead.lead_source),
                lead_status=option_text(lead.lead_status),
                industry=option_text(lead.industry),
                rating=option_text(lead.rating),
                website=lead.website,
                number_of_employees=lead.number_of_employees,
                annual_revenue=lead.annual_revenue,
                owner_id=lead.owner_id,
                address=lead.address,
                city=lead.city,
                state=lead.state,
                country=lead.country,
                postal_code=lead.postal_code,
                description=lead.description,
                is_deleted=False,
                # New leads are False; a converted import row arrives already converted.
                is_converted=bool(lead.is_converted),
                # A default follow-up, when the import gave the lead one.
                status_follow_up_due_at=lead.status_follow_up_due_at,
                status_follow_up_set_at=lead.status_follow_up_set_at,
            )
            for lead in leads
        ]
        # created_at / updated_at are filled in by the model's auto fields.
        DjangoLeadModel.objects.bulk_create(models, batch_size=self.IMPORT_BATCH_SIZE)
        # bulk_create sends no signal: one bump for the whole batch.
        count_cache.bump_affected(self._company_id, count_cache.LEADS)
        # bulk_create sends no signal either: compute the deadlines here.
        DjangoLeadAttentionRepository(company_id=self._company_id).recompute(
            [model.id for model in models]
        )
        return len(models)

    def get_many_for_update(self, lead_ids) -> dict[UUID, Lead]:
        ids = list(lead_ids)
        if not ids:
            return {}
        # Ordered by id so two batches locking the same leads never deadlock.
        models = (
            self._base_queryset()
            .select_for_update()
            .filter(id__in=ids, is_deleted=False)
            .order_by("id")
        )
        return {model.id: self._to_domain(model) for model in models}

    def bulk_update_fields(self, changes: dict[UUID, dict]) -> int:
        changes = {lead_id: values for lead_id, values in changes.items() if values}
        if not changes:
            return 0

        for values in changes.values():
            unknown = set(values) - self.IMPORT_UPDATE_FIELDS
            if unknown:
                raise ValueError(
                    f"Cannot update lead fields: {', '.join(sorted(unknown))}."
                )

        models = self._base_queryset().filter(
            id__in=list(changes),
            is_deleted=False,
            is_converted=False,
        )
        now = timezone.now()
        touched = []
        columns = {"updated_at"}
        for model in models:
            for name, value in changes[model.id].items():
                setattr(model, name, option_text(value))
                columns.add(name)
            # bulk_update does not run auto_now, so it is set here.
            model.updated_at = now
            touched.append(model)

        if touched:
            DjangoLeadModel.objects.bulk_update(
                touched, sorted(columns), batch_size=self.IMPORT_BATCH_SIZE
            )
            # bulk_update sends no signal: one bump for the whole batch.
            count_cache.bump_affected(self._company_id, count_cache.LEADS)
            # A changed status can close or re-open the deadline.
            DjangoLeadAttentionRepository(company_id=self._company_id).recompute(
                [model.id for model in touched]
            )
        return len(touched)

    def get_many_by_ids(self, ids: list[UUID]) -> list[Lead]:
        ids = list(ids)
        if not ids:
            return []

        # One query; the repository's company and soft-delete rules apply.
        models = (
            self._base_queryset()
            .filter(id__in=ids, is_deleted=False)
            .order_by("created_at", "id")
        )
        return [self._to_domain(model) for model in models]

    def count_by_owner_id(self, owner_id: UUID) -> int:
        return self._base_queryset().filter(owner_id=owner_id).count()

    def transfer_ownership(
        self,
        from_user_id: UUID,
        to_user_id: UUID,
    ) -> int:
        # Only the owner relationship (and updated_at) changes. Soft-deleted
        # Leads are included so the retired user keeps no ownership at all.
        updated = self._base_queryset().filter(
            owner_id=from_user_id,
        ).update(
            owner_id=to_user_id,
            updated_at=timezone.now(),
        )
        # QuerySet.update() sends no signal.
        if updated:
            count_cache.bump_affected(self._company_id, count_cache.LEADS)
        return updated

    @staticmethod
    def _to_domain(model: DjangoLeadModel) -> Lead:
        return Lead(
            # Basic information
            id=model.id,
            name=model.name,
            title=model.title,
            company_name=model.company_name,
            email=model.email,
            mobile_number=model.mobile_number,
            phone=model.phone,

            # Lead information
            lead_source=model.lead_source,
            lead_status=model.lead_status,
            industry=model.industry,
            rating=model.rating,

            # Business information
            website=model.website,
            number_of_employees=model.number_of_employees,
            annual_revenue=model.annual_revenue,

            # Ownership
            owner_id=model.owner_id,

            # Address
            address=model.address,
            city=model.city,
            state=model.state,
            country=model.country,
            postal_code=model.postal_code,

            # Additional information
            description=model.description,

            # Backend controlled lifecycle
            is_deleted=model.is_deleted,
            is_converted=model.is_converted,

            # Backend controlled timestamps
            created_at=model.created_at,
            updated_at=model.updated_at,

            # WhatsApp holding inbox
            whatsapp_conversation_id=model.whatsapp_conversation_id,
            first_contacted_at=model.first_contacted_at,
            name_pending=model.name_pending,
            next_action_due_at=model.next_action_due_at,
            status_follow_up_note=model.status_follow_up_note,
            status_follow_up_due_at=model.status_follow_up_due_at,
            status_follow_up_set_at=model.status_follow_up_set_at,
        )

    @staticmethod
    def _to_list_domain(model: DjangoLeadModel) -> Lead:
        """
        A Lead built from the list columns only (LIST_COLUMNS).

        Columns the list does not read are None. Reading one here would make
        Django load it with an extra query per row, so only loaded columns
        are touched. Use _to_domain for a full lead.
        """
        return Lead(
            id=model.id,
            name=model.name,
            title=None,
            company_name=model.company_name,
            email=model.email,
            mobile_number=model.mobile_number,
            phone=model.phone,
            lead_source=model.lead_source,
            lead_status=model.lead_status,
            industry=None,
            rating=None,
            website=None,
            number_of_employees=None,
            annual_revenue=None,
            owner_id=model.owner_id,
            address=None,
            city=None,
            state=None,
            country=None,
            postal_code=None,
            description=None,
            is_deleted=model.is_deleted,
            is_converted=model.is_converted,
            created_at=model.created_at,
            updated_at=model.updated_at,
            name_pending=model.name_pending,
            next_action_due_at=model.next_action_due_at,
            status_follow_up_note=model.status_follow_up_note,
            status_follow_up_due_at=model.status_follow_up_due_at,
            status_follow_up_set_at=model.status_follow_up_set_at,
        )

    def get_dedupe_index(self) -> dict:
        # What get_by_email does (and what this index reproduces):
        #   - tenant: self._base_queryset() -> only this company's leads;
        #   - email__iexact on the trimmed input -> case-insensitive match;
        #   - is_deleted=False -> deleted leads never match;
        #   - converted leads DO match (the caller decides what to do);
        #   - several matches -> the most recently created lead.
        # Here the same filter (company + is_deleted=False) is read once, and
        # each email is trimmed + lower-cased, so a lookup of
        # normalize_email(x) finds the lead get_by_email(x) would return.
        # Rows are read oldest first so that, for a repeated key, the newest
        # lead overwrites older ones. Only difference: exotic non-ASCII
        # letters whose upper/lower-casing is not symmetric (e.g. "ß") may
        # match differently from the database's iexact.
        # Phones are new for import (get_by_email has no phone rule): last 10
        # digits of phone or mobile_number, 7+ digits, same newest-wins rule.
        from src.modules.leads.application.services.lead_import_duplicates import (
            normalize_email,
            normalize_phone,
        )

        rows = (
            self._base_queryset()
            .filter(is_deleted=False)
            .order_by("created_at", "id")
            .values_list(
                "id", "name", "email", "phone", "mobile_number", "is_converted"
            )
            .iterator(chunk_size=2000)
        )

        emails: dict = {}
        phones: dict = {}
        for lead_id, name, email, phone, mobile, is_converted in rows:
            info = {"id": lead_id, "name": name, "is_converted": is_converted}
            email_key = normalize_email(email)
            if email_key is not None:
                emails[email_key] = info
            for raw in (phone, mobile):
                phone_key = normalize_phone(raw)
                if phone_key is not None:
                    phones[phone_key] = info

        return {"emails": emails, "phones": phones}
