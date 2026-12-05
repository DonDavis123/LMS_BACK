from rest_framework import status

from src.modules.picklists.test_picklists_api import (
    PicklistTestCase,
    create_url,
    update_url,
)


class RequiresDueDateFlagTests(PicklistTestCase):
    """Per-status switch: must a lead's next due date be chosen with this status?"""

    def _option(self, field, value):
        for option in self.options(self.sa, field, include_inactive="true"):
            if option["value"] == value:
                return option
        self.fail(f"{value!r} not found in {field}")

    def test_seeded_working_statuses_require_a_due_date(self):
        for value in ("Contacted", "Pre-Qualified", "Not Contacted", "Attempted to Contact"):
            self.assertTrue(self._option("lead_status", value)["requires_due_date"], value)

    def test_closing_statuses_and_none_do_not(self):
        for value in ("None", "Closed", "Lost Lead", "Junk Lead", "Not Qualified"):
            self.assertFalse(self._option("lead_status", value)["requires_due_date"], value)

    def test_new_status_requires_a_due_date_by_default(self):
        created = self.add(self.sa, "lead_status", "Demo Booked")
        self.assertTrue(created["requires_due_date"])

    def test_new_status_can_be_created_without_the_requirement(self):
        response = self.sa.post(
            create_url("lead_status"),
            {"value": "Parked", "requires_due_date": False},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        self.assertFalse(response.data["requires_due_date"])

    def test_flag_can_be_toggled(self):
        option_id = self._option("lead_status", "Contacted")["id"]
        off = self.sa.patch(update_url(option_id), {"requires_due_date": False}, format="json")
        self.assertEqual(off.status_code, status.HTTP_200_OK, off.content)
        self.assertFalse(off.data["requires_due_date"])
        self.assertFalse(self._option("lead_status", "Contacted")["requires_due_date"])

        on = self.sa.patch(update_url(option_id), {"requires_due_date": True}, format="json")
        self.assertTrue(on.data["requires_due_date"])

    def test_flag_is_ignored_outside_lead_status(self):
        response = self.sa.post(
            create_url("lead_source"),
            {"value": "Podcast", "requires_due_date": True},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        self.assertFalse(response.data["requires_due_date"])

    def test_built_in_none_cannot_be_changed(self):
        option_id = self._option("lead_status", "None")["id"]
        response = self.sa.patch(update_url(option_id), {"requires_due_date": True}, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_flag_must_be_a_boolean(self):
        option_id = self._option("lead_status", "Contacted")["id"]
        response = self.sa.patch(update_url(option_id), {"requires_due_date": "maybe"}, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_only_a_superadmin_can_change_it(self):
        option_id = self._option("lead_status", "Contacted")["id"]
        response = self.adm.patch(update_url(option_id), {"requires_due_date": False}, format="json")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_other_company_cannot_change_it(self):
        option_id = self._option("lead_status", "Contacted")["id"]
        response = self.sb.patch(update_url(option_id), {"requires_due_date": False}, format="json")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
