from datetime import date, datetime
from uuid import UUID

from django.db.models import Q, UUIDField
from django.db.models.functions import Coalesce, Lower

from src.modules.tasks.application.dto.get_task import GetTaskDTO
from src.modules.tasks.application.interfaces.task_repository import (
    TaskRepository,
)
from src.modules.shared.application.dto.list_query import FilterCondition, ListQuery, PaginatedResult
from src.modules.shared.infrastructure.caching import count_cache
from src.modules.shared.infrastructure.persistence.record_visibility import (
    scope_cache_parts,
    task_visibility,
)
from src.modules.shared.infrastructure.persistence.list_projection import (
    list_columns,
)
from src.modules.shared.infrastructure.persistence.phone_search import (
    filter_by_search,
)
from src.modules.shared.infrastructure.persistence.ordering import (
    SortableField,
    apply_ordering,
)
from src.modules.tasks.domain.entities.task import Task
from src.modules.tasks.domain.enums.task_priority import TaskPriority
from src.modules.tasks.domain.enums.task_status import TaskStatus

from .models import DjangoTaskModel


# A verified (closed) task is kept out of the task list unless the list is
# explicitly filtered on the verification status "Verified".
VERIFIED = "Verified"
PENDING_VERIFICATION = "Pending"
VERIFICATION_CHOICES = (PENDING_VERIFICATION, VERIFIED)


def _filter_selects_verified(filters: tuple[FilterCondition, ...]) -> bool:
    """True when a verification filter positively picks "Verified"."""
    for condition in filters:
        if condition.field != "verification":
            continue
        if condition.operator == "equals":
            values = [condition.value]
        elif condition.operator == "in" and isinstance(condition.value, list):
            values = condition.value
        else:
            # not_equals / not_in never bring verified tasks back.
            continue
        if any(
            isinstance(v, str) and v.strip().casefold() == VERIFIED.casefold()
            for v in values
        ):
            return True
    return False


class DjangoTaskRepository(TaskRepository):

    def __init__(self, *, company_id: UUID, visible_to_user_id: UUID | None = None):
        if company_id is None:
            raise ValueError("company_id is required.")
        self._company_id = company_id
        # Set for restricted roles (Relationship Manager): only the tasks that
        # belong to them or to their leads / contacts.
        self._visible_to_user_id = visible_to_user_id

    def _scope_cache_parts(self) -> dict:
        return scope_cache_parts(self._visible_to_user_id)

    def _base_queryset(self):
        queryset = DjangoTaskModel.objects.filter(company_id=self._company_id)
        if self._visible_to_user_id is not None:
            queryset = queryset.filter(
                task_visibility(self._company_id, self._visible_to_user_id)
            )
        return queryset

    # The task list returns the whole task row but only the *name* of each
    # related record, so the joins read just those columns.
    RELATED_NAME_COLUMNS = (
        "owner__name",
        "assigned_to__name",
        "lead__name",
        "contact__name",
        "account__account_name",
        "completed_by__name",
        "verified_by__name",
    )

    RELATED_SELECT = (
        "owner",
        "assigned_to",
        "lead",
        "contact",
        "account",
        "completed_by",
        "verified_by",
    )

    SORTABLE_FIELDS = {
        "subject": SortableField("subject", is_text=True),
        "due_date": SortableField("due_date"),
        "priority": SortableField("priority", is_text=True),
        "status": SortableField("status", is_text=True),
        # Annotation added by _annotate_related_sort(); only present when
        # the list is actually sorted by "Related To".
        "related_to": SortableField("related_to_sort"),
        "owner": SortableField("owner__name", is_text=True),
        "assigned_to": SortableField("assigned_to__name", is_text=True),
        "created_at": SortableField("created_at"),
        "completed_at": SortableField("completed_at"),
        "verified_at": SortableField("verified_at"),
        "completed_by": SortableField("completed_by__name", is_text=True),
        "verified_by": SortableField("verified_by__name", is_text=True),
    }

    @staticmethod
    def _annotate_related_sort(queryset, query: ListQuery):
        if query.sort_by != "related_to":
            return queryset
        return queryset.annotate(
            related_to_sort=Coalesce(
                Lower("lead__name"),
                Lower("contact__name"),
                Lower("account__account_name"),
            )
        )

    def save(self, task: Task) -> Task:
        model, created = self._base_queryset().update_or_create(
            id=task.id,
            defaults={
                "company_id": self._company_id,
                "subject": task.subject,
                "due_date": task.due_date,
                "priority": task.priority.value,
                "owner_id": task.owner_id,
                "assigned_to_id": task.assigned_to_id,
                "reminder_at": task.reminder_at,
                "lead_id": task.lead_id,
                "contact_id": task.contact_id,
                "account_id": task.account_id,
                "status": task.status.value,
                "description": task.description,
                "created_by_id": task.created_by_id,
                "is_deleted": task.is_deleted,
                "completed_at": task.completed_at,
                "completed_by_id": task.completed_by_id,
                "verified_at": task.verified_at,
                "verified_by_id": task.verified_by_id,
                "verification_note": task.verification_note,
            },
        )

        return self._to_domain(model)

    def get_by_id(self, task_id: UUID) -> Task | None:
        try:
            model = self._base_queryset().get(id=task_id)
        except DjangoTaskModel.DoesNotExist:
            return None

        return self._to_domain(model)

    def get_by_id_with_relations(self, task_id: UUID) -> GetTaskDTO | None:
        try:
            model = (
                self._base_queryset()
                .select_related(*self.RELATED_SELECT)
                .get(id=task_id, is_deleted=False)
            )
        except DjangoTaskModel.DoesNotExist:
            return None

        return self._to_dto(model)

    def get_by_due_date_range(self, start_date: date, end_date: date) -> list[Task]:
        models = (
            self._base_queryset()
            .filter(
                is_deleted=False,
                due_date__gte=start_date,
                due_date__lte=end_date,
            )
            .order_by("due_date", "id")
        )
        return [self._to_domain(model) for model in models]

    def get_all(self, query: ListQuery) -> PaginatedResult[Task]:
        # Task entities carry only ids, so nothing is joined to read the
        # rows. Filtering / sorting by a related name joins on its own.
        queryset = self._base_queryset().filter(is_deleted=False)

        queryset = self._apply_search(queryset, query.search)
        queryset = self._apply_filters(queryset, query.filters)
        # Verified tasks only show up when the verification filter asks for
        # them. The decision depends only on the filters, which are already
        # part of the cache key below.
        hide_verified = not _filter_selects_verified(query.filters)
        if hide_verified:
            queryset = queryset.filter(verified_at__isnull=True)
        # Every condition that narrows the queryset above is part of the cache key.
        total = count_cache.get_or_count(
            self._company_id,
            count_cache.TASKS,
            count_cache.build_filter_parts(
                query.search,
                query.filters,
                **self._scope_cache_parts(),
                variant="all",
                is_deleted=False,
                hide_verified=hide_verified,
            ),
            queryset.count,
        )
        queryset = self._annotate_related_sort(queryset, query)
        queryset = apply_ordering(queryset, query, self.SORTABLE_FIELDS)

        offset = (query.page - 1) * query.page_size
        models = queryset[offset:offset + query.page_size]

        return PaginatedResult(
            results=[self._to_domain(model) for model in models],
            page=query.page,
            page_size=query.page_size,
            total=total,
        )

    def get_all_with_relations(self, query: ListQuery) -> PaginatedResult[GetTaskDTO]:
        queryset = (
            self._base_queryset()
            .select_related(*self.RELATED_SELECT)
            .only(*list_columns(DjangoTaskModel, *self.RELATED_NAME_COLUMNS))
            .filter(is_deleted=False)
        )

        queryset = self._apply_search(queryset, query.search)
        queryset = self._apply_filters(queryset, query.filters)
        # Verified tasks only show up when the verification filter asks for
        # them. The decision depends only on the filters, which are already
        # part of the cache key below.
        hide_verified = not _filter_selects_verified(query.filters)
        if hide_verified:
            queryset = queryset.filter(verified_at__isnull=True)
        # Every condition that narrows the queryset above is part of the cache key.
        total = count_cache.get_or_count(
            self._company_id,
            count_cache.TASKS,
            count_cache.build_filter_parts(
                query.search,
                query.filters,
                **self._scope_cache_parts(),
                variant="with_relations",
                is_deleted=False,
                hide_verified=hide_verified,
            ),
            queryset.count,
        )
        queryset = self._annotate_related_sort(queryset, query)
        queryset = apply_ordering(queryset, query, self.SORTABLE_FIELDS)

        offset = (query.page - 1) * query.page_size
        models = queryset[offset:offset + query.page_size]

        return PaginatedResult(
            results=[
                self._to_dto(model)
                for model in models
            ],
            page=query.page,
            page_size=query.page_size,
            total=total,
        )

    @staticmethod
    def _apply_search(queryset, search: str | None):
        if not search:
            return queryset
        # Tasks have no phone column, so only the text conditions apply.
        return filter_by_search(
            queryset,
            search,
            Q(subject__icontains=search)
            | Q(lead__name__icontains=search)
            | Q(contact__name__icontains=search)
            | Q(account__account_name__icontains=search)
            | Q(owner__name__icontains=search)
            | Q(assigned_to__name__icontains=search),
            (),
        )

    @staticmethod
    def _apply_filters(queryset, filters: tuple[FilterCondition, ...]):
        text_fields = {
            "subject": "subject",
            "contact_name": "contact__name",
        }
        choice_fields = {
            "priority": "priority",
            "status": "status",
        }
        date_fields = {
            "due_date": "due_date",
        }
        datetime_fields = {
            "created_at": "created_at",
            "updated_at": "updated_at",
            "completed_at": "completed_at",
        }
        uuid_fields = {
            "created_by": "created_by_id",
            "completed_by": "completed_by_id",
            "verified_by": "verified_by_id",
            "owner": "owner_id",
            "assigned_to": "assigned_to_id",
        }

        for condition in filters:
            field = condition.field
            operator = condition.operator
            value = condition.value

            if field in text_fields:
                queryset = DjangoTaskRepository._apply_text_filter(
                    queryset, text_fields[field], operator, value, field
                )
            elif field in choice_fields:
                queryset = DjangoTaskRepository._apply_choice_filter(
                    queryset, choice_fields[field], operator, value, field
                )
            elif field in date_fields:
                queryset = DjangoTaskRepository._apply_date_filter(
                    queryset, date_fields[field], operator, value, field
                )
            elif field in datetime_fields:
                queryset = DjangoTaskRepository._apply_datetime_filter(
                    queryset, datetime_fields[field], operator, value, field
                )
            elif field in uuid_fields:
                queryset = DjangoTaskRepository._apply_uuid_filter(
                    queryset, uuid_fields[field], operator, value, field
                )
            elif field == "responsible":
                # The user a task is actually for: its assignee when there
                # is one, otherwise its owner. Used by the dashboard so an
                # assigned task shows for the assignee, not for the owner.
                if "responsible_id" not in queryset.query.annotations:
                    queryset = queryset.annotate(
                        responsible_id=Coalesce(
                            "assigned_to_id",
                            "owner_id",
                            output_field=UUIDField(),
                        )
                    )
                queryset = DjangoTaskRepository._apply_uuid_filter(
                    queryset, "responsible_id", operator, value, field
                )
            elif field == "verification":
                queryset = DjangoTaskRepository._apply_verification_filter(
                    queryset, operator, value, field
                )
            elif field == "related_to":
                queryset = DjangoTaskRepository._apply_related_to_filter(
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
        value = DjangoTaskRepository._require_string(value, field)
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
        allowed = {key for key, _ in DjangoTaskModel._meta.get_field(db_field).choices}

        if operator in {"equals", "not_equals"}:
            if not isinstance(value, str) or value not in allowed:
                raise ValueError(f"Invalid value for choice field '{field}'.")
            lookup = {db_field: value}
            return queryset.filter(**lookup) if operator == "equals" else queryset.exclude(**lookup)

        if operator in {"in", "not_in"}:
            if not isinstance(value, list) or not value or any(v not in allowed for v in value):
                raise ValueError(f"Value for '{field}' must be a non-empty list of valid choices.")
            lookup = {f"{db_field}__in": value}
            return queryset.filter(**lookup) if operator == "in" else queryset.exclude(**lookup)

        raise ValueError(f"Operator '{operator}' is not supported for choice field '{field}'.")

    @staticmethod
    def _apply_verification_filter(queryset, operator, value, field):
        def condition(choice: str) -> Q:
            if choice == VERIFIED:
                return Q(verified_at__isnull=False)
            # Pending: completed and not yet verified.
            return Q(
                status=TaskStatus.COMPLETED.value,
                verified_at__isnull=True,
            )

        if operator in {"equals", "not_equals"}:
            if not isinstance(value, str) or value not in VERIFICATION_CHOICES:
                raise ValueError(f"Invalid value for choice field '{field}'.")
            q = condition(value)
            return queryset.filter(q) if operator == "equals" else queryset.exclude(q)

        if operator in {"in", "not_in"}:
            if (
                not isinstance(value, list)
                or not value
                or any(v not in VERIFICATION_CHOICES for v in value)
            ):
                raise ValueError(
                    f"Value for '{field}' must be a non-empty list of valid choices."
                )
            q = Q()
            for choice in dict.fromkeys(value):
                q |= condition(choice)
            return queryset.filter(q) if operator == "in" else queryset.exclude(q)

        raise ValueError(f"Operator '{operator}' is not supported for choice field '{field}'.")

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
            start = DjangoTaskRepository._parse_date(value["from"], field)
            end = DjangoTaskRepository._parse_date(value["to"], field)
            if start > end:
                raise ValueError(f"'from' must not be after 'to' for '{field}'.")
            return queryset.filter(**{f"{db_field}__range": (start, end)})

        parsed = DjangoTaskRepository._parse_date(value, field)
        if operator == "equals":
            return queryset.filter(**{db_field: parsed})
        if operator == "before":
            return queryset.filter(**{f"{db_field}__lt": parsed})
        if operator == "after":
            return queryset.filter(**{f"{db_field}__gt": parsed})
        raise ValueError(f"Operator '{operator}' is not supported for date field '{field}'.")

    @staticmethod
    def _parse_datetime(value, field):
        if not isinstance(value, str):
            raise ValueError(f"Value for '{field}' must be an ISO date/datetime string.")
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            try:
                return date.fromisoformat(value)
            except ValueError:
                raise ValueError(f"Invalid date/datetime value for '{field}'.")

    @staticmethod
    def _apply_datetime_filter(queryset, db_field, operator, value, field):
        if operator == "between":
            if not isinstance(value, dict) or "from" not in value or "to" not in value:
                raise ValueError(f"Value for '{field}' must contain 'from' and 'to'.")
            start = DjangoTaskRepository._parse_datetime(value["from"], field)
            end = DjangoTaskRepository._parse_datetime(value["to"], field)
            if start > end:
                raise ValueError(f"'from' must not be after 'to' for '{field}'.")
            return queryset.filter(**{f"{db_field}__range": (start, end)})

        parsed = DjangoTaskRepository._parse_datetime(value, field)
        if operator == "equals":
            return queryset.filter(**{db_field: parsed})
        if operator == "before":
            return queryset.filter(**{f"{db_field}__lt": parsed})
        if operator == "after":
            return queryset.filter(**{f"{db_field}__gt": parsed})
        raise ValueError(f"Operator '{operator}' is not supported for datetime field '{field}'.")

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
            values = [parse_uuid(item) for item in value]
            lookup = {f"{db_field}__in": values}
            return queryset.filter(**lookup) if operator == "in" else queryset.exclude(**lookup)

        raise ValueError(f"Operator '{operator}' is not supported for relationship field '{field}'.")

    @staticmethod
    def _apply_related_to_filter(queryset, operator, value, field):
        value = DjangoTaskRepository._require_string(value, field)
        lookups = {
            "contains": "icontains",
            "equals": "iexact",
            "starts_with": "istartswith",
            "ends_with": "iendswith",
        }
        if operator not in lookups and operator not in {"not_contains", "not_equals"}:
            raise ValueError(f"Operator '{operator}' is not supported for field '{field}'.")

        lookup = "icontains" if operator == "not_contains" else "iexact" if operator == "not_equals" else lookups[operator]
        condition = (
            Q(**{f"lead__name__{lookup}": value})
            | Q(**{f"contact__name__{lookup}": value})
            | Q(**{f"account__account_name__{lookup}": value})
        )
        return queryset.exclude(condition) if operator in {"not_contains", "not_equals"} else queryset.filter(condition)

    def soft_delete_by_lead_id(self, lead_id: UUID) -> None:
        updated = self._base_queryset().filter(
            lead_id=lead_id,
            is_deleted=False,
        ).update(
            is_deleted=True,
        )
        # QuerySet.update() sends no signal.
        if updated:
            count_cache.bump_affected(self._company_id, count_cache.TASKS)

    def soft_delete_by_contact_id(self, contact_id: UUID) -> None:
        updated = self._base_queryset().filter(
            contact_id=contact_id,
            is_deleted=False,
        ).update(
            is_deleted=True,
        )
        # QuerySet.update() sends no signal.
        if updated:
            count_cache.bump_affected(self._company_id, count_cache.TASKS)

    def soft_delete_by_account_id(self, account_id: UUID) -> None:
        # Account-only tasks are not valid in the current Task business rules.
        # Keep this repository operation defensive for any legacy/invalid rows.
        updated = self._base_queryset().filter(
            account_id=account_id,
            contact_id__isnull=True,
            lead_id__isnull=True,
            is_deleted=False,
        ).update(
            is_deleted=True,
        )
        # QuerySet.update() sends no signal.
        if updated:
            count_cache.bump_affected(self._company_id, count_cache.TASKS)

    def unlink_account_from_contact_tasks(self, account_id: UUID) -> None:
        # Account is optional when a Task is associated with a Contact.
        # Deleting the Account must not destroy that Contact task.
        updated = self._base_queryset().filter(
            account_id=account_id,
            contact_id__isnull=False,
            is_deleted=False,
        ).update(
            account_id=None,
        )
        # QuerySet.update() sends no signal.
        if updated:
            count_cache.bump_affected(self._company_id, count_cache.TASKS)

    def count_by_owner_id(self, owner_id: UUID) -> int:
        return self._base_queryset().filter(owner_id=owner_id).count()

    def delete_by_owner_id(self, owner_id: UUID) -> int:
        # Physical deletion, including already soft-deleted Tasks. Reminders
        # and Notifications attached to these Tasks are removed by the
        # existing CASCADE relationships.
        deleted, _ = self._base_queryset().filter(
            owner_id=owner_id,
        ).delete()
        # Signals fire per row; one explicit bump covers the batch too.
        if deleted:
            count_cache.bump_affected(self._company_id, count_cache.TASKS)
        return deleted

    def count_awaiting_verification(self) -> int:
        return self._base_queryset().filter(
            is_deleted=False,
            status=TaskStatus.COMPLETED.value,
            verified_at__isnull=True,
        ).count()

    def count_blocking_for_lead(self, lead_id: UUID) -> tuple[int, int]:
        # Deliberately not restricted by the caller's visibility: every
        # task linked to the lead counts, whoever owns it.
        tasks = DjangoTaskModel.objects.filter(
            company_id=self._company_id,
            lead_id=lead_id,
            is_deleted=False,
        )
        unfinished = tasks.exclude(status=TaskStatus.COMPLETED.value).count()
        awaiting = tasks.filter(
            status=TaskStatus.COMPLETED.value,
            verified_at__isnull=True,
        ).count()
        return unfinished, awaiting

    @staticmethod
    def _to_dto(model: DjangoTaskModel) -> GetTaskDTO:
        return GetTaskDTO(
            task=DjangoTaskRepository._to_domain(model),
            lead_name=model.lead.name if model.lead else None,
            contact_name=model.contact.name if model.contact else None,
            account_name=model.account.account_name if model.account else None,
            owner_name=model.owner.name if model.owner else None,
            assigned_to_name=model.assigned_to.name if model.assigned_to else None,
            completed_by_name=model.completed_by.name if model.completed_by else None,
            verified_by_name=model.verified_by.name if model.verified_by else None,
        )

    @staticmethod
    def _to_domain(model: DjangoTaskModel) -> Task:
        return Task(
            id=model.id,
            subject=model.subject,
            due_date=model.due_date,
            priority=TaskPriority(model.priority),
            owner_id=model.owner_id,
            reminder_at=model.reminder_at,
            lead_id=model.lead_id,
            contact_id=model.contact_id,
            account_id=model.account_id,
            status=TaskStatus(model.status),
            description=model.description,
            created_by_id=model.created_by_id,
            created_at=model.created_at,
            updated_at=model.updated_at,
            is_deleted=model.is_deleted,
            assigned_to_id=model.assigned_to_id,
            completed_at=model.completed_at,
            completed_by_id=model.completed_by_id,
            verified_at=model.verified_at,
            verified_by_id=model.verified_by_id,
            verification_note=model.verification_note,
        )
