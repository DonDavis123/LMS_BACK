import re
from datetime import date
from uuid import UUID

from django.db.models import CharField, F, Func, OuterRef, Q, Subquery, Value
from django.db.models.functions import Lower, Trim
from django.utils import timezone

from src.modules.contacts.application.interfaces.contact_repository import (
    ContactRepository,
)
from src.modules.contacts.domain.entities.contact import Contact
from src.modules.shared.application.dto.list_query import FilterCondition, ListQuery, PaginatedResult
from src.modules.shared.infrastructure.caching import count_cache
from src.modules.shared.infrastructure.persistence.datetime_filters import (
    apply_datetime_filter,
)
from src.modules.shared.infrastructure.persistence.phone_search import (
    filter_by_search,
)
from src.modules.shared.infrastructure.persistence.ordering import (
    SortableField,
    apply_ordering,
)
from src.modules.shared.infrastructure.persistence.record_visibility import (
    contact_visibility,
    scope_cache_parts,
)
from src.modules.tasks.domain.enums.task_status import TaskStatus
from src.modules.tasks.infrastructure.persistence.models import (
    DjangoTaskModel,
)

from .django_contact_model import DjangoContactModel


class DjangoContactRepository(ContactRepository):

    SORTABLE_FIELDS = {
        "name": SortableField("name", is_text=True),
        "account": SortableField("account__account_name", is_text=True),
        "email": SortableField("email", is_text=True),
        "phone": SortableField("phone", is_text=True),
        "contact_owner": SortableField("contact_owner__name", is_text=True),
        "created_at": SortableField("created_at"),
    }

    # Columns the contact list reads. Everything else (addresses,
    # description, extra phones, ...) stays in the database for list requests.
    LIST_COLUMNS = (
        "id",
        "name",
        "email",
        "phone",
        "mobile",
        "account",
        "account__account_name",
        "contact_owner",
        "contact_owner__name",
        "email_opt_out",
        "created_by",
        "modified_by",
        "created_at",
        "updated_at",
        "is_deleted",
    )

    def __init__(self, *, company_id: UUID, visible_to_user_id: UUID | None = None):
        if company_id is None:
            raise ValueError("company_id is required.")
        self._company_id = company_id
        # Set for restricted roles (Relationship Manager): only their contacts.
        self._visible_to_user_id = visible_to_user_id

    def _scope_cache_parts(self) -> dict:
        return scope_cache_parts(self._visible_to_user_id)

    def _base_queryset(self):
        queryset = DjangoContactModel.objects.filter(company_id=self._company_id)
        if self._visible_to_user_id is not None:
            queryset = queryset.filter(
                contact_visibility(self._company_id, self._visible_to_user_id)
            )
        return queryset

    def save(self, contact: Contact) -> Contact:
        # A contact may only report to a contact of the same company. Soft-
        # deleted contacts are still rows of this company, so an existing
        # (legacy) link to one of them keeps working.
        if (
            contact.reporting_to_id is not None
            and not self._base_queryset().filter(id=contact.reporting_to_id).exists()
        ):
            raise ValueError("Reporting contact not found.")

        model, created = self._base_queryset().update_or_create(
            id=contact.id,
            defaults={
                # Always the repository's own company, never the entity's.
                "company_id": self._company_id,

                "account_id": contact.account_id,
                "contact_owner_id": contact.contact_owner_id,
                "name": contact.name,
                "email": contact.email,
                "secondary_email": contact.secondary_email,
                "phone": contact.phone,
                "other_phone": contact.other_phone,
                "mobile": contact.mobile,
                "home_phone": contact.home_phone,
                "assistant_phone": contact.assistant_phone,
                "title": contact.title,
                "department": contact.department,
                "lead_source": contact.lead_source,
                "vendor_name": contact.vendor_name,
                "date_of_birth": contact.date_of_birth,
                "assistant": contact.assistant,
                "email_opt_out": contact.email_opt_out,
                "reporting_to_id": contact.reporting_to_id,
                "mailing_address": contact.mailing_address,
                "mailing_city": contact.mailing_city,
                "mailing_state": contact.mailing_state,
                "mailing_country": contact.mailing_country,
                "mailing_postal_code": contact.mailing_postal_code,
                "other_address": contact.other_address,
                "description": contact.description,
                "created_by_id": contact.created_by_id,
                "created_at": contact.created_at,
                "modified_by_id": contact.modified_by_id,
                "updated_at": contact.updated_at,
                "is_deleted": contact.is_deleted,
            },
        )

        return self._to_domain(model)

    def get_by_id(self, contact_id: UUID) -> Contact | None:
        try:
            model = self._base_queryset().get(
                
              id=contact_id,
              is_deleted=False,
    
            )
        except DjangoContactModel.DoesNotExist:
            return None

        return self._to_domain(model)

    def unlink_account_contacts(
      self,
      account_id: UUID,
    ) -> None:
      updated = self._base_queryset().filter(
          account_id=account_id,
      ).update(
          account_id=None,
      )
      # QuerySet.update() sends no signal.
      if updated:
          count_cache.bump_affected(self._company_id, count_cache.CONTACTS)

    def get_by_id_with_relations(
    self,
    contact_id: UUID,
) -> tuple[Contact, str | None, str | None] | None:

      try:
          model = (
              self._base_queryset()
              .select_related(
                  "account",
                  "contact_owner",
              )
              .get(
                  id=contact_id,
                  is_deleted=False,
              )
          )
      except DjangoContactModel.DoesNotExist:
          return None

      return (
        self._to_domain(model),
        model.account.account_name if model.account else None,
        model.contact_owner.name if model.contact_owner else None,
    )
    

    def get_all_with_relations(
        self,
        query: ListQuery,
    ) -> PaginatedResult[
        tuple[
            Contact,
            str | None,
            str | None,
            date | None,
            str | None,
        ]
    ]:
        next_task_subquery = (
            DjangoTaskModel.objects
            .filter(
                contact_id=OuterRef("pk"),
                is_deleted=False,
            )
            .exclude(
                status=TaskStatus.COMPLETED.value,
            )
            .order_by("due_date", "created_at")
        )

        queryset = (
            self._base_queryset()
            .select_related(
                "account",
                "contact_owner",
            )
            # Only the columns the list shows (see LIST_COLUMNS); the joins
            # read just the account / owner name.
            .only(*self.LIST_COLUMNS)
            .filter(is_deleted=False)
            .annotate(
                next_task_due_date=Subquery(
                    next_task_subquery.values("due_date")[:1],
                ),
                next_task_status=Subquery(
                    next_task_subquery.values("status")[:1],
                ),
            )
        )

        if query.search:
            queryset = filter_by_search(
                queryset,
                query.search,
                Q(name__icontains=query.search)
                | Q(email__icontains=query.search)
                | Q(secondary_email__icontains=query.search),
                ("phone", "mobile", "other_phone", "home_phone", "assistant_phone"),
            )
        queryset = self._apply_filters(queryset, query.filters)
        # Every condition that narrows the queryset above is part of the cache key.
        total = count_cache.get_or_count(
            self._company_id,
            count_cache.CONTACTS,
            count_cache.build_filter_parts(
                query.search,
                query.filters,
                **self._scope_cache_parts(),
                is_deleted=False,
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
                    model.account.account_name if model.account else None,
                    model.contact_owner.name if model.contact_owner else None,
                    model.next_task_due_date,
                    model.next_task_status,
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
            "email": "email",
            "secondary_email": "secondary_email",
            "title": "title",
            "department": "department",
            "lead_source": "lead_source",
            "vendor_name": "vendor_name",
            "assistant": "assistant",
            "mailing_address": "mailing_address",
            "mailing_city": "mailing_city",
            "mailing_state": "mailing_state",
            "mailing_country": "mailing_country",
            "mailing_postal_code": "mailing_postal_code",
            "other_address": "other_address",
            "description": "description",
            "account_name": "account__account_name",
            "contact_owner_name": "contact_owner__name",
        }
        # Phone numbers are compared by their digits, so "98765 43210",
        # "(98765) 43-210" and "9876543210" all match the same contact.
        phone_fields = {
            "phone": "phone",
            "other_phone": "other_phone",
            "mobile": "mobile",
            "home_phone": "home_phone",
            "assistant_phone": "assistant_phone",
        }
        date_fields = {
            "date_of_birth": "date_of_birth",
        }
        datetime_fields = {
            "created_at": "created_at",
            "updated_at": "updated_at",
        }
        uuid_fields = {
            "account_id": "account_id",
            "contact_owner_id": "contact_owner_id",
            "reporting_to_id": "reporting_to_id",
            "account": "account_id",
            "contact_owner": "contact_owner_id",
            "reporting_to": "reporting_to_id",
        }
        boolean_fields = {
            "email_opt_out": "email_opt_out",
        }

        for condition in filters:
            field = condition.field
            operator = condition.operator
            value = condition.value

            if field in text_fields:
                queryset = DjangoContactRepository._apply_text_filter(
                    queryset, text_fields[field], operator, value, field
                )
            elif field in phone_fields:
                queryset = DjangoContactRepository._apply_phone_filter(
                    queryset, phone_fields[field], operator, value, field
                )
            elif field in date_fields:
                queryset = DjangoContactRepository._apply_date_filter(
                    queryset, date_fields[field], operator, value, field
                )
            elif field in datetime_fields:
                queryset = apply_datetime_filter(
                    queryset, datetime_fields[field], operator, value, field
                )
            elif field in uuid_fields:
                queryset = DjangoContactRepository._apply_uuid_filter(
                    queryset, uuid_fields[field], operator, value, field
                )
            elif field in boolean_fields:
                queryset = DjangoContactRepository._apply_boolean_filter(
                    queryset, boolean_fields[field], operator, value, field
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
        value = DjangoContactRepository._require_string(value, field)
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
    def _apply_phone_filter(queryset, db_field, operator, value, field):
        """Text filter on a phone column that ignores spaces, dashes, dots,
        brackets and a leading "+" on both sides. A value with no digits at
        all falls back to the plain text filter."""
        value = DjangoContactRepository._require_string(value, field)
        digits = re.sub(r"\D", "", value)
        if not digits:
            return DjangoContactRepository._apply_text_filter(
                queryset, db_field, operator, value, field
            )
        lookups = {
            "contains": ("contains", False),
            "equals": ("exact", False),
            "starts_with": ("startswith", False),
            "ends_with": ("endswith", False),
            "not_contains": ("contains", True),
            "not_equals": ("exact", True),
        }
        if operator not in lookups:
            raise ValueError(f"Operator '{operator}' is not supported for text field '{field}'.")
        lookup, negated = lookups[operator]
        # One alias per condition, so two phone filters never collide.
        alias = f"{db_field}_digits_{len(queryset.query.annotations)}"
        queryset = queryset.alias(
            **{
                alias: Func(
                    F(db_field),
                    Value(r"\D"),
                    Value(""),
                    Value("g"),
                    function="REGEXP_REPLACE",
                    output_field=CharField(),
                )
            }
        )
        condition = {f"{alias}__{lookup}": digits}
        return queryset.exclude(**condition) if negated else queryset.filter(**condition)

    @staticmethod
    def _parse_date(value, field):
        if not isinstance(value, str):
            raise ValueError(f"Value for '{field}' must be an ISO date string.")
        try:
            return date.fromisoformat(value)
        except ValueError:
            raise ValueError(f"Invalid date value for '{field}'.")

    @staticmethod
    def _apply_date_filter(queryset, db_field, operator, value, field):
        if operator == "between":
            if not isinstance(value, dict) or "from" not in value or "to" not in value:
                raise ValueError(f"Value for '{field}' must contain 'from' and 'to'.")
            start = DjangoContactRepository._parse_date(value["from"], field)
            end = DjangoContactRepository._parse_date(value["to"], field)
            if start > end:
                raise ValueError(f"'from' must not be after 'to' for '{field}'.")
            return queryset.filter(**{f"{db_field}__range": (start, end)})

        parsed = DjangoContactRepository._parse_date(value, field)
        if operator == "equals":
            return queryset.filter(**{db_field: parsed})
        if operator == "before":
            return queryset.filter(**{f"{db_field}__lt": parsed})
        if operator == "after":
            return queryset.filter(**{f"{db_field}__gt": parsed})
        raise ValueError(f"Operator '{operator}' is not supported for date field '{field}'.")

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
    def _apply_boolean_filter(queryset, db_field, operator, value, field):
        if operator not in {"equals", "not_equals"} or not isinstance(value, bool):
            raise ValueError(f"Value for boolean field '{field}' must be true or false.")
        lookup = {db_field: value}
        return queryset.filter(**lookup) if operator == "equals" else queryset.exclude(**lookup)

    def get_by_account_id_with_owner(
        self,
        account_id: UUID,
    ) -> list[tuple[Contact, str | None]]:
      models = (
          self._base_queryset()
          .select_related("contact_owner")
          .filter(
              account_id=account_id,
              is_deleted=False,
          )
          .order_by("name", "id")
      )

      return [
          (
              self._to_domain(model),
              model.contact_owner.name if model.contact_owner else None,
          )
          for model in models
      ]

    def find_conversion_matches(
    self,
    name: str,
    email: str | None,
    phone: str | None,
    mobile: str | None,
) -> list[Contact]:

      queryset = self._base_queryset().filter(
         is_deleted=False,
       )

      matches = queryset.filter(
          name__iexact=name,
      )

      if email:
          email_matches = queryset.filter(
              email__iexact=email,
          )

          matches = matches | email_matches

      if phone:
          phone_matches = queryset.filter(
              phone=phone,
          )

          matches = matches | phone_matches

      if mobile:
          mobile_matches = queryset.filter(
              mobile=mobile,
          )

          matches = matches | mobile_matches

      matches = matches.distinct()

      return [
          self._to_domain(model)
          for model in matches
      ]

    def find_for_import_matching(
        self,
        emails: set[str],
        phone_endings: set[str],
    ) -> list[Contact]:
        emails = {email for email in emails if email}
        phone_endings = {ending for ending in phone_endings if ending}
        if not emails and not phone_endings:
            return []

        condition = Q()
        if emails:
            condition |= Q(_email_key__in=emails)
        for ending in phone_endings:
            condition |= Q(phone__endswith=ending) | Q(mobile__endswith=ending)

        models = (
            self._base_queryset()
            .filter(is_deleted=False)
            .annotate(_email_key=Lower(Trim("email")))
            .filter(condition)
            .order_by("created_at", "id")
        )
        return [self._to_domain(model) for model in models]

    def bulk_create_for_import(self, contacts: list[Contact]) -> int:
        """Insert new contacts in one query (lead import, converted rows).

        Always the repository's own company, never the entity's. Imported
        contacts never report to another contact, so no reporting check is
        needed. Must run inside the caller's transaction.
        """
        contacts = list(contacts)
        if not contacts:
            return 0
        models = [
            DjangoContactModel(
                id=contact.id,
                company_id=self._company_id,
                account_id=contact.account_id,
                contact_owner_id=contact.contact_owner_id,
                name=contact.name,
                email=contact.email,
                secondary_email=contact.secondary_email,
                phone=contact.phone,
                other_phone=contact.other_phone,
                mobile=contact.mobile,
                home_phone=contact.home_phone,
                assistant_phone=contact.assistant_phone,
                title=contact.title,
                department=contact.department,
                lead_source=contact.lead_source,
                vendor_name=contact.vendor_name,
                date_of_birth=contact.date_of_birth,
                assistant=contact.assistant,
                email_opt_out=contact.email_opt_out,
                reporting_to_id=contact.reporting_to_id,
                mailing_address=contact.mailing_address,
                mailing_city=contact.mailing_city,
                mailing_state=contact.mailing_state,
                mailing_country=contact.mailing_country,
                mailing_postal_code=contact.mailing_postal_code,
                other_address=contact.other_address,
                description=contact.description,
                created_by_id=contact.created_by_id,
                created_at=contact.created_at,
                modified_by_id=contact.modified_by_id,
                updated_at=contact.updated_at,
                is_deleted=contact.is_deleted,
            )
            for contact in contacts
        ]
        DjangoContactModel.objects.bulk_create(models, batch_size=500)
        # bulk_create sends no signal: one bump for the whole batch.
        count_cache.bump_affected(self._company_id, count_cache.CONTACTS)
        return len(models)

    def bulk_set_account_for_import(self, links: dict[UUID, UUID]) -> int:
        """Attach existing contacts to accounts: ``{contact_id: account_id}``.

        One UPDATE per account. Only contacts of this company that have no
        account yet are touched. Must run inside the caller's transaction.
        """
        if not links:
            return 0
        by_account: dict[UUID, list[UUID]] = {}
        for contact_id, account_id in links.items():
            by_account.setdefault(account_id, []).append(contact_id)
        now = timezone.now()
        changed = 0
        for account_id, contact_ids in by_account.items():
            changed += (
                self._base_queryset()
                .filter(id__in=contact_ids, account_id__isnull=True)
                .update(account_id=account_id, updated_at=now)
            )
        # QuerySet.update() sends no signal: one bump for the whole batch.
        if changed:
            count_cache.bump_affected(self._company_id, count_cache.CONTACTS)
        return changed

    def get_many_by_ids(self, ids: list[UUID]) -> list[Contact]:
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
        return self._base_queryset().filter(
            contact_owner_id=owner_id,
        ).count()

    def transfer_ownership(
        self,
        from_user_id: UUID,
        to_user_id: UUID,
    ) -> int:
        # created_by / modified_by are historical and intentionally untouched.
        updated = self._base_queryset().filter(
            contact_owner_id=from_user_id,
        ).update(
            contact_owner_id=to_user_id,
            updated_at=timezone.now(),
        )
        # QuerySet.update() sends no signal.
        if updated:
            count_cache.bump_affected(self._company_id, count_cache.CONTACTS)
        return updated

    @staticmethod
    def _to_list_domain(model: DjangoContactModel) -> Contact:
        """
        A Contact built from the list columns only (LIST_COLUMNS).

        Columns the list does not read are None. Reading one here would make
        Django load it with an extra query per row, so only loaded columns
        are touched. Use _to_domain for a full contact.
        """
        return Contact(
            id=model.id,
            account_id=model.account_id,
            contact_owner_id=model.contact_owner_id,
            name=model.name,
            email=model.email,
            secondary_email=None,
            phone=model.phone,
            other_phone=None,
            mobile=model.mobile,
            home_phone=None,
            assistant_phone=None,
            title=None,
            department=None,
            lead_source=None,
            vendor_name=None,
            date_of_birth=None,
            assistant=None,
            email_opt_out=model.email_opt_out,
            reporting_to_id=None,
            mailing_address=None,
            mailing_city=None,
            mailing_state=None,
            mailing_country=None,
            mailing_postal_code=None,
            other_address=None,
            description=None,
            created_by_id=model.created_by_id,
            created_at=model.created_at,
            modified_by_id=model.modified_by_id,
            updated_at=model.updated_at,
            is_deleted=model.is_deleted,
        )

    @staticmethod
    def _to_domain(model: DjangoContactModel) -> Contact:
        return Contact(
            id=model.id,
            account_id=model.account_id,
            contact_owner_id=model.contact_owner_id,
            name=model.name,
            email=model.email,
            secondary_email=model.secondary_email,
            phone=model.phone,
            other_phone=model.other_phone,
            mobile=model.mobile,
            home_phone=model.home_phone,
            assistant_phone=model.assistant_phone,
            title=model.title,
            department=model.department,
            lead_source=model.lead_source,
            vendor_name=model.vendor_name,
            date_of_birth=model.date_of_birth,
            assistant=model.assistant,
            email_opt_out=model.email_opt_out,
            reporting_to_id=model.reporting_to_id,
            mailing_address=model.mailing_address,
            mailing_city=model.mailing_city,
            mailing_state=model.mailing_state,
            mailing_country=model.mailing_country,
            mailing_postal_code=model.mailing_postal_code,
            other_address=model.other_address,
            description=model.description,
            created_by_id=model.created_by_id,
            created_at=model.created_at,
            modified_by_id=model.modified_by_id,
            updated_at=model.updated_at,
            is_deleted=model.is_deleted,
        )