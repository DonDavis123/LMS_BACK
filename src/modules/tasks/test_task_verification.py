import importlib
import json
from datetime import timedelta
from types import SimpleNamespace

from django.apps import apps as django_apps
from django.db import connection
from django.test import SimpleTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from src.modules.contacts.infrastructure.persistence.django_contact_model import (
    DjangoContactModel,
)
from src.modules.accounts.infrastructure.persistence.django_account_model import (
    DjangoAccountModel,
)
from src.modules.leads.infrastructure.persistence.django_lead_attention_repository import (
    DjangoLeadAttentionRepository,
)
from src.modules.leads.infrastructure.persistence.django_lead_model import (
    DjangoLeadModel,
)
from src.modules.shared.application.dto.list_query import FilterCondition, ListQuery
from src.modules.shared.tests.tenancy.factories import (
    authenticated_client,
    default_test_company,
    make_company,
    make_user,
)
from src.modules.tasks.infrastructure.persistence.django_task_repository import (
    DjangoTaskRepository,
)
from src.modules.tasks.infrastructure.persistence.models import DjangoTaskModel
from src.modules.timeline.infrastructure.persistence.django_timeline_repository import (
    DjangoTimelineRepository,
)
from src.modules.users.infrastructure.persistence.models import User

COMPLETED = "Completed"


class TaskVerificationTestBase(APITestCase):
    def setUp(self):
        self.company = default_test_company()
        self.admin = make_user(self.company, User.Role.ADMIN, name="Ada Admin")
        self.superadmin = make_user(self.company, User.Role.SUPERADMIN, name="Sam Super")
        self.manager = make_user(self.company, User.Role.SALES_MANAGER, name="Mia Manager")
        self.executive = make_user(self.company, User.Role.SALES_EXECUTIVE, name="Eli Exec")
        self.rm = make_user(self.company, User.Role.RELATIONSHIP_MANAGER, name="Rae RM")

        self.lead = DjangoLeadModel.objects.create(
            company=self.company, name="Acme Lead", owner=self.admin
        )
        now = timezone.now()
        self.account = DjangoAccountModel.objects.create(
            company=self.company,
            account_owner=self.admin,
            account_name="Globex Corp",
            created_by=self.admin,
            created_at=now,
            modified_by=self.admin,
            updated_at=now,
        )
        self.contact = DjangoContactModel.objects.create(
            company=self.company,
            account=self.account,
            contact_owner=self.admin,
            name="Carla Contact",
            created_by=self.admin,
            created_at=now,
            modified_by=self.admin,
            updated_at=now,
        )

    # -- helpers ---------------------------------------------------------

    def as_user(self, user):
        self.client.force_authenticate(user)
        return self.client

    def make_task(self, subject="Task", task_status="Not Started", verified=False, **extra):
        data = dict(
            company=self.company,
            subject=subject,
            owner=self.admin,
            created_by=self.admin,
            status=task_status,
        )
        if task_status == COMPLETED:
            data["completed_at"] = timezone.now()
            data["completed_by"] = self.admin
        if verified:
            data["verified_at"] = timezone.now()
            data["verified_by"] = self.admin
        data.update(extra)
        return DjangoTaskModel.objects.create(**data)

    def list_tasks(self, filters=None, search=None, **params):
        query = dict(params)
        if filters is not None:
            query["filters"] = json.dumps(filters)
        if search is not None:
            query["search"] = search
        response = self.client.get("/api/tasks/", query)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        return response

    def subjects(self, filters=None, search=None):
        response = self.list_tasks(filters, search, page_size=50)
        return sorted(row["subject"] for row in response.data["results"])

    @staticmethod
    def verification_filter(operator, value):
        return [{"field": "verification", "operator": operator, "value": value}]


class CompletionTrackingTests(TaskVerificationTestBase):
    def test_completing_a_task_sets_completed_at_and_by(self):
        self.as_user(self.admin)
        task = self.make_task("Finish report", "In Progress")

        response = self.client.patch(
            f"/api/tasks/{task.id}/", {"status": COMPLETED}, format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertIsNotNone(response.data["completed_at"])
        self.assertEqual(str(response.data["completed_by_id"]), str(self.admin.id))
        self.assertEqual(response.data["verification_status"], "Pending")
        task.refresh_from_db()
        self.assertIsNotNone(task.completed_at)
        self.assertEqual(task.completed_by_id, self.admin.id)
        self.assertIsNone(task.verified_at)

    def test_moving_a_completed_task_back_clears_completion(self):
        self.as_user(self.admin)
        task = self.make_task("Finish report", COMPLETED)

        response = self.client.patch(
            f"/api/tasks/{task.id}/", {"status": "In Progress"}, format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["verification_status"], "Not Completed")
        task.refresh_from_db()
        self.assertIsNone(task.completed_at)
        self.assertIsNone(task.completed_by_id)

    def test_task_created_as_completed_records_completion(self):
        self.as_user(self.admin)

        response = self.client.post(
            "/api/tasks/",
            {"subject": "Already done", "owner_id": str(self.admin.id), "status": COMPLETED},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        task = DjangoTaskModel.objects.get(id=response.data["id"])
        self.assertIsNotNone(task.completed_at)
        self.assertEqual(task.completed_by_id, self.admin.id)
        self.assertIsNone(task.verified_at)

    def test_patch_cannot_set_completion_or_verification_fields(self):
        self.as_user(self.admin)
        task = self.make_task("Done", COMPLETED)

        response = self.client.patch(
            f"/api/tasks/{task.id}/",
            {
                "subject": "Done again",
                "verified_at": timezone.now().isoformat(),
                "verified_by_id": str(self.admin.id),
                "verification_note": "sneaky",
                "completed_by_id": str(self.manager.id),
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        task.refresh_from_db()
        self.assertEqual(task.subject, "Done again")
        self.assertIsNone(task.verified_at)
        self.assertIsNone(task.verified_by_id)
        self.assertIsNone(task.verification_note)
        self.assertEqual(task.completed_by_id, self.admin.id)

    def test_create_cannot_set_verification_fields(self):
        self.as_user(self.admin)

        response = self.client.post(
            "/api/tasks/",
            {
                "subject": "Sneaky",
                "owner_id": str(self.admin.id),
                "status": COMPLETED,
                "verified_at": timezone.now().isoformat(),
                "verified_by_id": str(self.admin.id),
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        task = DjangoTaskModel.objects.get(id=response.data["id"])
        self.assertIsNone(task.verified_at)
        self.assertIsNone(task.verified_by_id)


class DefaultListVisibilityTests(TaskVerificationTestBase):
    def setUp(self):
        super().setUp()
        self.as_user(self.admin)
        self.make_task("Open one", "In Progress")
        self.make_task("Waiting done", COMPLETED)
        self.make_task("Closed done", COMPLETED, verified=True)

    def test_default_list_hides_verified_tasks(self):
        self.assertEqual(self.subjects(), ["Open one", "Waiting done"])

    def test_verification_equals_verified_shows_only_verified(self):
        self.assertEqual(
            self.subjects(self.verification_filter("equals", "Verified")),
            ["Closed done"],
        )

    def test_verification_in_both_shows_pending_and_verified(self):
        self.assertEqual(
            self.subjects(self.verification_filter("in", ["Verified", "Pending"])),
            ["Closed done", "Waiting done"],
        )

    def test_verification_not_equals_verified_keeps_them_hidden(self):
        self.assertEqual(
            self.subjects(self.verification_filter("not_equals", "Verified")),
            ["Open one", "Waiting done"],
        )

    def test_verification_not_in_verified_keeps_them_hidden(self):
        self.assertEqual(
            self.subjects(self.verification_filter("not_in", ["Verified"])),
            ["Open one", "Waiting done"],
        )

    def test_verification_equals_pending_is_completed_and_unverified_only(self):
        self.assertEqual(
            self.subjects(self.verification_filter("equals", "Pending")),
            ["Waiting done"],
        )

    def test_invalid_verification_value_is_rejected(self):
        for operator, value in (
            ("equals", "Closed"),
            ("in", ["Verified", "Nope"]),
            ("in", []),
            ("contains", "Verified"),
        ):
            response = self.client.get(
                "/api/tasks/",
                {"filters": json.dumps(self.verification_filter(operator, value))},
            )
            self.assertEqual(
                response.status_code, status.HTTP_400_BAD_REQUEST, (operator, value)
            )

    def test_total_differs_between_hidden_and_shown_back_to_back(self):
        """The hide decision is part of the count-cache key."""
        for _ in range(2):  # second round is served from the cache
            default = self.list_tasks()
            shown = self.list_tasks(self.verification_filter("in", ["Verified", "Pending"]))
            only_verified = self.list_tasks(self.verification_filter("equals", "Verified"))

            self.assertEqual(default.data["pagination"]["total"], 2)
            self.assertEqual(shown.data["pagination"]["total"], 2)
            self.assertEqual(only_verified.data["pagination"]["total"], 1)

        # And a change bumps the version, so the numbers follow.
        self.make_task("Another closed", COMPLETED, verified=True)
        self.assertEqual(self.list_tasks().data["pagination"]["total"], 2)
        self.assertEqual(
            self.list_tasks(self.verification_filter("equals", "Verified")).data[
                "pagination"
            ]["total"],
            2,
        )

    def test_get_all_without_relations_applies_the_same_rule(self):
        repository = DjangoTaskRepository(company_id=self.company.id)

        hidden = repository.get_all(ListQuery(page_size=50))
        shown = repository.get_all(
            ListQuery(
                filters=(FilterCondition("verification", "equals", "Verified"),),
                page_size=50,
            )
        )

        self.assertEqual(sorted(t.subject for t in hidden.results), ["Open one", "Waiting done"])
        self.assertEqual(hidden.total, 2)
        self.assertEqual([t.subject for t in shown.results], ["Closed done"])
        self.assertEqual(shown.total, 1)

    def test_new_sort_and_filter_fields_work(self):
        response = self.client.get(
            "/api/tasks/",
            {"sort_by": "completed_at", "sort_direction": "asc", "page_size": 50},
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)

        for field in ("verified_at", "completed_by", "verified_by"):
            response = self.client.get(
                "/api/tasks/",
                {
                    "sort_by": field,
                    "sort_direction": "desc",
                    "filters": json.dumps(self.verification_filter("equals", "Verified")),
                },
            )
            self.assertEqual(response.status_code, status.HTTP_200_OK, (field, response.data))

        response = self.client.get(
            "/api/tasks/",
            {
                "filters": json.dumps(
                    [{"field": "completed_by", "operator": "equals", "value": str(self.admin.id)}]
                )
            },
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["pagination"]["total"], 1)  # "Waiting done"

        response = self.client.get(
            "/api/tasks/",
            {
                "filters": json.dumps(
                    [
                        {
                            "field": "completed_at",
                            "operator": "after",
                            "value": (timezone.now() - timedelta(days=1)).isoformat(),
                        }
                    ]
                )
            },
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["pagination"]["total"], 1)

    def test_read_response_carries_verification_fields_and_names(self):
        response = self.list_tasks(self.verification_filter("equals", "Verified"))
        row = response.data["results"][0]

        self.assertEqual(row["verification_status"], "Verified")
        self.assertEqual(row["completed_by_name"], "Ada Admin")
        self.assertEqual(row["verified_by_name"], "Ada Admin")
        self.assertIsNotNone(row["verified_at"])

        open_row = next(
            r for r in self.list_tasks(page_size=50).data["results"] if r["subject"] == "Open one"
        )
        self.assertEqual(open_row["verification_status"], "Not Completed")
        self.assertIsNone(open_row["completed_at"])
        self.assertIsNone(open_row["verified_by_name"])

        detail = self.client.get(
            f"/api/tasks/{DjangoTaskModel.objects.get(subject='Closed done').id}/"
        )
        self.assertEqual(detail.status_code, status.HTTP_200_OK)
        self.assertEqual(detail.data["verified_by_name"], "Ada Admin")
        self.assertEqual(detail.data["verification_status"], "Verified")

    def test_list_query_count_does_not_grow_with_the_number_of_rows(self):
        """completed_by / verified_by names come from the join, not per row."""
        filters = self.verification_filter("equals", "Verified")
        self.list_tasks(filters, page_size=50)  # warm caches

        with CaptureQueriesContext(connection) as one_row:
            self.list_tasks(filters, page_size=50)

        for index in range(5):
            self.make_task(f"Extra {index}", COMPLETED, verified=True)
        self.list_tasks(filters, page_size=50)  # warm the count after the bump

        with CaptureQueriesContext(connection) as many_rows:
            response = self.list_tasks(filters, page_size=50)

        self.assertEqual(len(response.data["results"]), 6)
        self.assertEqual(len(one_row), len(many_rows))


class SearchTests(TaskVerificationTestBase):
    def setUp(self):
        super().setUp()
        self.as_user(self.admin)
        self.make_task("Call the supplier", "In Progress")
        self.make_task("Prepare quote", "Not Started", lead=self.lead)
        self.make_task("Send contract", "Not Started", contact=self.contact, account=self.account)
        self.make_task("Hidden budget review", COMPLETED, verified=True)
        self.make_task("Verified supplier audit", COMPLETED, verified=True, lead=self.lead)
        self.make_task("Assigned work", "In Progress", assigned_to=self.manager)

    def test_search_by_subject(self):
        self.assertEqual(self.subjects(search="supplier"), ["Call the supplier"])

    def test_search_by_related_lead_contact_and_company_name(self):
        self.assertEqual(self.subjects(search="Acme"), ["Prepare quote"])
        self.assertEqual(self.subjects(search="Carla"), ["Send contract"])
        self.assertEqual(self.subjects(search="Globex"), ["Send contract"])

    def test_search_by_owner_and_assignee_name(self):
        self.assertIn("Call the supplier", self.subjects(search="Ada Admin"))
        self.assertEqual(self.subjects(search="Mia Manager"), ["Assigned work"])

    def test_search_combines_with_filters(self):
        filters = [{"field": "status", "operator": "equals", "value": "Not Started"}]
        self.assertEqual(self.subjects(filters, "Acme"), ["Prepare quote"])
        self.assertEqual(self.subjects(filters, "supplier"), [])

    def test_search_combines_with_pagination_and_sorting(self):
        response = self.list_tasks(
            search="o", page_size=2, page=1, sort_by="subject", sort_direction="asc"
        )
        total = response.data["pagination"]["total"]
        self.assertGreater(total, 2)
        self.assertEqual(len(response.data["results"]), 2)
        subjects = [row["subject"] for row in response.data["results"]]
        self.assertEqual(subjects, sorted(subjects, key=str.lower))
        self.assertNotIn("Hidden budget review", subjects)

    def test_search_with_verification_filter_shows_verified_match(self):
        filters = self.verification_filter("equals", "Verified")
        self.assertEqual(self.subjects(filters, "supplier"), ["Verified supplier audit"])
        self.assertEqual(self.subjects(filters, "Acme"), ["Verified supplier audit"])

    def test_search_matching_only_a_verified_task_stays_hidden_by_default(self):
        response = self.list_tasks(search="budget review")
        self.assertEqual(response.data["results"], [])
        self.assertEqual(response.data["pagination"]["total"], 0)

        shown = self.list_tasks(
            self.verification_filter("equals", "Verified"), search="budget review"
        )
        self.assertEqual(shown.data["pagination"]["total"], 1)

    def test_search_total_is_not_shared_with_the_unsearched_list(self):
        for _ in range(2):
            self.assertEqual(self.list_tasks(search="budget").data["pagination"]["total"], 0)
            self.assertEqual(self.list_tasks().data["pagination"]["total"], 4)

    def test_search_also_applies_to_the_entity_list_without_relations(self):
        repository = DjangoTaskRepository(company_id=self.company.id)
        result = repository.get_all(ListQuery(search="Acme", page_size=50))
        self.assertEqual([t.subject for t in result.results], ["Prepare quote"])


class VerifyTaskTests(TaskVerificationTestBase):
    def verify(self, task, user=None, **body):
        if user is not None:
            self.as_user(user)
        return self.client.post(f"/api/tasks/{task.id}/verify/", body, format="json")

    def test_admin_and_superadmin_can_verify(self):
        for user in (self.admin, self.superadmin):
            task = self.make_task(f"Done by {user.name}", COMPLETED)
            response = self.verify(task, user, note="Looks good")

            self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
            self.assertEqual(response.data["verification_status"], "Verified")
            self.assertEqual(response.data["verification_note"], "Looks good")
            task.refresh_from_db()
            self.assertIsNotNone(task.verified_at)
            self.assertEqual(task.verified_by_id, user.id)
            self.assertEqual(task.status, COMPLETED)

    def test_admin_can_verify_a_task_they_completed_themselves(self):
        self.as_user(self.admin)
        task = self.make_task("My own work", "In Progress")
        self.client.patch(f"/api/tasks/{task.id}/", {"status": COMPLETED}, format="json")

        response = self.verify(task)

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        task.refresh_from_db()
        self.assertEqual(task.completed_by_id, self.admin.id)
        self.assertEqual(task.verified_by_id, self.admin.id)

    def test_other_roles_get_403_and_nothing_changes(self):
        task = self.make_task("Done", COMPLETED)

        for user in (self.manager, self.executive, self.rm):
            response = self.verify(task, user)
            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN, user.role)

        task.refresh_from_db()
        self.assertIsNone(task.verified_at)

    def test_verification_requires_authentication(self):
        task = self.make_task("Done", COMPLETED)
        self.client.force_authenticate(None)
        response = self.client.post(f"/api/tasks/{task.id}/verify/", {}, format="json")
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_cannot_verify_a_task_that_is_not_completed(self):
        task = self.make_task("Still going", "In Progress")
        response = self.verify(task, self.admin)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        task.refresh_from_db()
        self.assertIsNone(task.verified_at)

    def test_cannot_verify_twice(self):
        task = self.make_task("Done", COMPLETED)
        self.assertEqual(self.verify(task, self.admin).status_code, status.HTTP_200_OK)
        first = DjangoTaskModel.objects.get(id=task.id).verified_at

        response = self.verify(task)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(DjangoTaskModel.objects.get(id=task.id).verified_at, first)

    def test_unknown_and_deleted_tasks_are_rejected(self):
        self.as_user(self.admin)
        deleted = self.make_task("Gone", COMPLETED, is_deleted=True)
        self.assertEqual(self.verify(deleted).status_code, status.HTTP_400_BAD_REQUEST)

        response = self.client.post(
            "/api/tasks/00000000-0000-4000-8000-000000000000/verify/", {}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_note_is_limited_to_1000_characters(self):
        task = self.make_task("Done", COMPLETED)
        response = self.verify(task, self.admin, note="x" * 1001)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_task_from_another_company_is_not_found(self):
        other_company = make_company("Other Co")
        other_admin = make_user(other_company, User.Role.ADMIN)
        other_task = DjangoTaskModel.objects.create(
            company=other_company,
            subject="Foreign",
            owner=other_admin,
            created_by=other_admin,
            status=COMPLETED,
        )

        response = self.verify(other_task, self.admin)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        other_task.refresh_from_db()
        self.assertIsNone(other_task.verified_at)


class VerifiedTaskLockTests(TaskVerificationTestBase):
    def setUp(self):
        super().setUp()
        self.as_user(self.admin)
        self.task = self.make_task("Closed", COMPLETED, verified=True)

    def test_patch_on_verified_task_is_rejected(self):
        for body in (
            {"subject": "New subject"},
            {"status": "In Progress"},
            {"description": "x"},
        ):
            response = self.client.patch(f"/api/tasks/{self.task.id}/", body, format="json")
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, body)
            self.assertEqual(
                response.data["detail"],
                "Verified tasks cannot be edited. Reopen the task first.",
            )

        self.task.refresh_from_db()
        self.assertEqual(self.task.subject, "Closed")
        self.assertEqual(self.task.status, COMPLETED)
        self.assertIsNotNone(self.task.verified_at)

    def test_unverified_completed_task_can_still_be_reopened_by_status_patch(self):
        pending = self.make_task("Pending", COMPLETED)
        for user in (self.manager, self.executive):
            # Anyone who can edit the task may move it back to an open status.
            response = self.as_user(user).patch(
                f"/api/tasks/{pending.id}/", {"status": "In Progress"}, format="json"
            )
            self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
            DjangoTaskModel.objects.filter(id=pending.id).update(status=COMPLETED)

    def test_non_admin_cannot_delete_a_verified_task_but_admin_can(self):
        for user in (self.manager, self.executive):
            response = self.as_user(user).delete(f"/api/tasks/{self.task.id}/")
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, user.role)
            self.task.refresh_from_db()
            self.assertFalse(self.task.is_deleted)

        response = self.as_user(self.admin).delete(f"/api/tasks/{self.task.id}/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.task.refresh_from_db()
        self.assertTrue(self.task.is_deleted)

    def test_non_admin_can_delete_an_unverified_completed_task(self):
        pending = self.make_task("Pending", COMPLETED)
        response = self.as_user(self.executive).delete(f"/api/tasks/{pending.id}/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)


class ReopenTaskTests(TaskVerificationTestBase):
    def reopen(self, task, user=None, **body):
        if user is not None:
            self.as_user(user)
        return self.client.post(f"/api/tasks/{task.id}/reopen/", body, format="json")

    def test_admin_reopens_verified_task_and_it_returns_to_the_default_list(self):
        task = self.make_task("Closed", COMPLETED, verified=True, verification_note="ok")
        self.as_user(self.admin)
        self.assertNotIn("Closed", self.subjects())

        response = self.reopen(task)

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["status"], "In Progress")
        self.assertEqual(response.data["verification_status"], "Not Completed")
        task.refresh_from_db()
        self.assertEqual(task.status, "In Progress")
        for field in (
            "verified_at",
            "verified_by_id",
            "verification_note",
            "completed_at",
            "completed_by_id",
        ):
            self.assertIsNone(getattr(task, field), field)
        self.assertIn("Closed", self.subjects())

        # Unlocked: it can be edited and completed again (pending, not verified).
        response = self.client.patch(
            f"/api/tasks/{task.id}/", {"status": COMPLETED}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["verification_status"], "Pending")

    def test_reopen_to_a_chosen_open_status(self):
        task = self.make_task("Closed", COMPLETED, verified=True)
        response = self.reopen(task, self.superadmin, status="Waiting for Input")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["status"], "Waiting for Input")

    def test_reopen_cannot_target_completed(self):
        task = self.make_task("Closed", COMPLETED, verified=True)
        response = self.reopen(task, self.admin, status=COMPLETED)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        task.refresh_from_db()
        self.assertIsNotNone(task.verified_at)

    def test_non_admin_gets_403(self):
        task = self.make_task("Closed", COMPLETED, verified=True)
        for user in (self.manager, self.executive, self.rm):
            response = self.reopen(task, user)
            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN, user.role)
        task.refresh_from_db()
        self.assertIsNotNone(task.verified_at)
        self.assertEqual(task.status, COMPLETED)

    def test_reopening_an_unverified_task_is_a_400(self):
        for task in (
            self.make_task("Pending", COMPLETED),
            self.make_task("Open", "In Progress"),
        ):
            response = self.reopen(task, self.admin)
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class BulkVerifyTests(TaskVerificationTestBase):
    def bulk(self, ids, user=None, **extra):
        if user is not None:
            self.as_user(user)
        return self.client.post(
            "/api/tasks/bulk-verify/",
            {"task_ids": [str(i) for i in ids], **extra},
            format="json",
        )

    def test_mixed_result_per_task(self):
        pending_a = self.make_task("A", COMPLETED)
        pending_b = self.make_task("B", COMPLETED)
        open_task = self.make_task("C", "In Progress")
        already = self.make_task("D", COMPLETED, verified=True)
        deleted = self.make_task("E", COMPLETED, is_deleted=True)
        missing = "00000000-0000-4000-8000-000000000000"

        response = self.bulk(
            [pending_a.id, open_task.id, already.id, deleted.id, missing, pending_b.id, pending_a.id],
            self.admin,
            note="Batch",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["verified"], [str(pending_a.id), str(pending_b.id)])
        skipped = {row["id"]: row["reason"] for row in response.data["skipped"]}
        self.assertEqual(
            set(skipped),
            {str(open_task.id), str(already.id), str(deleted.id), missing},
        )
        self.assertEqual(skipped[str(already.id)], "Task is already verified.")
        self.assertEqual(skipped[missing], "Task not found.")
        self.assertEqual(skipped[str(deleted.id)], "Task not found.")
        for task in (pending_a, pending_b):
            task.refresh_from_db()
            self.assertIsNotNone(task.verified_at)
            self.assertEqual(task.verification_note, "Batch")
        open_task.refresh_from_db()
        self.assertIsNone(open_task.verified_at)

    def test_other_company_task_is_never_touched(self):
        other_company = make_company("Other Co")
        other_admin = make_user(other_company, User.Role.ADMIN)
        foreign = DjangoTaskModel.objects.create(
            company=other_company,
            subject="Foreign",
            owner=other_admin,
            created_by=other_admin,
            status=COMPLETED,
        )
        mine = self.make_task("Mine", COMPLETED)

        response = self.bulk([foreign.id, mine.id], self.admin)

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["verified"], [str(mine.id)])
        self.assertEqual(
            response.data["skipped"], [{"id": str(foreign.id), "reason": "Task not found."}]
        )
        foreign.refresh_from_db()
        self.assertIsNone(foreign.verified_at)

    def test_relationship_manager_is_refused_and_nothing_is_verified(self):
        own = self.make_task("RM own", COMPLETED, owner=self.rm, created_by=self.rm)
        other = self.make_task("Admin task", COMPLETED)

        response = self.bulk([own.id, other.id], self.rm)

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(
            DjangoTaskModel.objects.filter(verified_at__isnull=False).count(), 0
        )

    def test_other_roles_get_403(self):
        task = self.make_task("A", COMPLETED)
        for user in (self.manager, self.executive):
            self.assertEqual(self.bulk([task.id], user).status_code, status.HTTP_403_FORBIDDEN)

    def test_list_size_is_validated(self):
        self.as_user(self.admin)
        self.assertEqual(self.bulk([]).status_code, status.HTTP_400_BAD_REQUEST)
        too_many = [f"00000000-0000-4000-8000-{i:012d}" for i in range(101)]
        self.assertEqual(self.bulk(too_many).status_code, status.HTTP_400_BAD_REQUEST)
        exactly_max = too_many[:100]
        response = self.bulk(exactly_max)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(len(response.data["skipped"]), 100)

    def test_invalid_ids_are_rejected(self):
        self.as_user(self.admin)
        response = self.client.post(
            "/api/tasks/bulk-verify/", {"task_ids": ["not-a-uuid"]}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class TimelineTests(TaskVerificationTestBase):
    def events(self, entity_type, entity_id):
        repository = DjangoTimelineRepository(company_id=self.company.id)
        return [e["event_type"] for e in repository.get_for_entity(entity_type, entity_id)]

    def test_verify_and_reopen_are_recorded_on_task_lead_and_contact(self):
        by_lead = self.make_task("Lead task", COMPLETED, lead=self.lead)
        by_contact = self.make_task(
            "Contact task", COMPLETED, contact=self.contact, account=self.account
        )
        self.as_user(self.admin)

        self.assertEqual(
            self.client.post(f"/api/tasks/{by_lead.id}/verify/", {"note": "ok"}, format="json").status_code,
            200,
        )
        self.assertEqual(
            self.client.post(f"/api/tasks/{by_contact.id}/verify/", {}, format="json").status_code,
            200,
        )

        self.assertIn("TASK_VERIFIED", self.events("TASK", by_lead.id))
        self.assertIn("TASK_VERIFIED", self.events("LEAD", self.lead.id))
        self.assertIn("TASK_VERIFIED", self.events("TASK", by_contact.id))
        self.assertIn("TASK_VERIFIED", self.events("CONTACT", self.contact.id))
        self.assertIn("TASK_VERIFIED", self.events("ACCOUNT", self.account.id))

        self.client.post(f"/api/tasks/{by_lead.id}/reopen/", {}, format="json")

        self.assertIn("TASK_REOPENED", self.events("TASK", by_lead.id))
        self.assertIn("TASK_REOPENED", self.events("LEAD", self.lead.id))

    def test_a_failed_verification_records_nothing(self):
        task = self.make_task("Open", "In Progress", lead=self.lead)
        self.as_user(self.admin)
        self.client.post(f"/api/tasks/{task.id}/verify/", {}, format="json")
        self.assertNotIn("TASK_VERIFIED", self.events("TASK", task.id))


class MigrationBackfillTests(TaskVerificationTestBase):
    def test_completed_tasks_are_backfilled_as_verified(self):
        migration = importlib.import_module(
            "src.modules.tasks.migrations.0007_task_completion_verification"
        )
        long_ago = timezone.now() - timedelta(days=30)
        completed = self.make_task("Legacy done", COMPLETED)
        open_task = self.make_task("Legacy open", "In Progress")
        # Recreate the pre-migration state.
        DjangoTaskModel.objects.filter(id=completed.id).update(
            completed_at=None, completed_by=None, verified_at=None, verified_by=None,
            updated_at=long_ago,
        )

        migration.backfill_completed_tasks_as_verified(
            django_apps, SimpleNamespace(connection=connection)
        )

        completed.refresh_from_db()
        open_task.refresh_from_db()
        self.assertEqual(completed.completed_at, long_ago)
        self.assertEqual(completed.verified_at, long_ago)
        self.assertEqual(completed.updated_at, long_ago)  # auto_now not triggered
        self.assertIsNone(completed.verified_by_id)
        self.assertIsNone(open_task.completed_at)
        self.assertIsNone(open_task.verified_at)


class OtherModulesRegressionTests(TaskVerificationTestBase):
    """Verified tasks stay ``Completed``, so every "not Completed = open"
    consumer keeps treating them exactly like any other completed task."""

    def test_contact_next_task_ignores_completed_and_verified_tasks(self):
        self.make_task("Verified", COMPLETED, verified=True, contact=self.contact,
                       due_date=timezone.now().date())
        self.make_task("Pending", COMPLETED, contact=self.contact,
                       due_date=timezone.now().date())
        self.as_user(self.admin)

        response = self.client.get("/api/contacts/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        row = next(r for r in response.data["results"] if r["name"] == "Carla Contact")
        self.assertIsNone(row["next_task_due_date"])
        self.assertIsNone(row["next_task_status"])

        self.make_task("Open", "In Progress", contact=self.contact,
                       due_date=timezone.now().date())
        response = self.client.get("/api/contacts/")
        row = next(r for r in response.data["results"] if r["name"] == "Carla Contact")
        self.assertEqual(row["next_task_status"], "In Progress")

    def test_daily_briefing_filter_excludes_verified_and_pending_completed(self):
        self.make_task("Open", "In Progress")
        self.make_task("Pending", COMPLETED)
        self.make_task("Verified", COMPLETED, verified=True)
        repository = DjangoTaskRepository(company_id=self.company.id)

        result = repository.get_all_with_relations(
            ListQuery(
                filters=(FilterCondition("status", "not_equals", COMPLETED),),
                page_size=50,
            )
        )

        self.assertEqual([dto.task.subject for dto in result.results], ["Open"])

    def test_lead_attention_treats_a_verified_task_like_any_completed_task(self):
        repo = DjangoLeadAttentionRepository(company_id=self.company.id)
        due = timezone.now().date() + timedelta(days=3)
        same_moment = timezone.now() - timedelta(days=1)

        def next_action_for(name, **task_extra):
            lead = DjangoLeadModel.objects.create(
                company=self.company, name=name, owner=self.admin
            )
            DjangoTaskModel.objects.create(
                company=self.company, subject="T", owner=self.admin,
                created_by=self.admin, lead=lead, due_date=due, **task_extra,
            )
            # Completed tasks count as an action at their updated_at.
            DjangoTaskModel.objects.filter(lead=lead).update(updated_at=same_moment)
            repo.recompute([lead.id])
            return DjangoLeadModel.objects.get(pk=lead.id).next_action_due_at

        pending = next_action_for("L pending", status=COMPLETED)
        verified = next_action_for(
            "L verified", status=COMPLETED, verified_at=timezone.now()
        )

        self.assertEqual(pending, verified)

    def test_count_awaiting_verification(self):
        self.make_task("Open", "In Progress")
        self.make_task("Pending", COMPLETED)
        self.make_task("Pending deleted", COMPLETED, is_deleted=True)
        self.make_task("Verified", COMPLETED, verified=True)

        repository = DjangoTaskRepository(company_id=self.company.id)
        self.assertEqual(repository.count_awaiting_verification(), 1)


class DomainTests(SimpleTestCase):
    def _task(self, **overrides):
        from src.modules.tasks.domain.entities.task import Task
        from uuid import uuid4

        return Task.create(
            subject="Domain", owner_id=uuid4(), created_by_id=uuid4(), **overrides
        )

    def test_status_derivation_and_lifecycle(self):
        from uuid import uuid4
        from src.modules.tasks.domain.enums.task_status import TaskStatus

        task = self._task()
        actor = uuid4()
        self.assertEqual(task.verification_status, "Not Completed")
        with self.assertRaises(ValueError):
            task.verify(actor)  # not completed
        with self.assertRaises(ValueError):
            task.mark_completed(actor)  # status is not Completed yet

        task.status = TaskStatus.COMPLETED
        task.mark_completed(actor)
        self.assertEqual(task.verification_status, "Pending")
        task.verify(actor, "fine")
        self.assertTrue(task.is_verified)
        self.assertEqual(task.verification_status, "Verified")
        with self.assertRaises(ValueError):
            task.verify(actor)  # twice

        with self.assertRaises(ValueError):
            task.reopen_verified(TaskStatus.COMPLETED)
        task.reopen_verified()
        self.assertEqual(task.status, TaskStatus.IN_PROGRESS)
        self.assertFalse(task.is_verified)
        self.assertIsNone(task.completed_at)
        with self.assertRaises(ValueError):
            task.reopen_verified()  # no longer verified

    def test_leaving_completed_clears_verification(self):
        from uuid import uuid4
        from src.modules.tasks.domain.enums.task_status import TaskStatus

        task = self._task(status=TaskStatus.COMPLETED)
        actor = uuid4()
        task.mark_completed(actor)
        task.verify(actor)

        task.status = TaskStatus.IN_PROGRESS
        task.clear_completion()

        self.assertIsNone(task.verified_at)
        self.assertIsNone(task.verified_by_id)
        self.assertIsNone(task.verification_note)
        self.assertIsNone(task.completed_at)

    def test_deleted_task_cannot_be_verified(self):
        from uuid import uuid4
        from src.modules.tasks.domain.enums.task_status import TaskStatus

        task = self._task(status=TaskStatus.COMPLETED)
        task.soft_delete()
        with self.assertRaises(ValueError):
            task.verify(uuid4())
