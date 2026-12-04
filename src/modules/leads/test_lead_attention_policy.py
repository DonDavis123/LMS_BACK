from datetime import date, datetime, timedelta, timezone as dt_tz
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase

from src.modules.leads.domain.services.lead_attention_policy import (
    LeadAttentionInput,
    compute_next_action_due_at,
)

TZ = ZoneInfo("Asia/Kolkata")
CREATED = datetime(2026, 1, 10, 8, 0, tzinfo=dt_tz.utc)


def make(**overrides) -> LeadAttentionInput:
    values = dict(
        created_at=CREATED,
        lead_status="New Lead",
        is_deleted=False,
        is_converted=False,
        open_task_due_dates=(),
        pending_call_times=(),
        has_completed_action=False,
    )
    values.update(overrides)
    return LeadAttentionInput(**values)


def compute(data):
    return compute_next_action_due_at(data, tz=TZ)


class LeadAttentionPolicyTests(SimpleTestCase):
    def test_excluded_statuses_never_alert(self):
        for status in ("Junk Lead", "Lost Lead", "Not Qualified", "Closed"):
            self.assertIsNone(compute(make(lead_status=status)), status)

    def test_excluded_status_ignores_case_and_spaces(self):
        for status in ("  junk lead ", "LOST LEAD", "nOt QuAlIfIeD", "\tClosed\n"):
            self.assertIsNone(compute(make(lead_status=status)), status)

    def test_untouched_lead_uses_created_plus_default(self):
        self.assertEqual(compute(make()), CREATED + timedelta(hours=24))

    def test_task_only(self):
        result = compute(make(open_task_due_dates=[date(2026, 1, 12)]))
        self.assertEqual(result, datetime(2026, 1, 13, 9, 0, tzinfo=TZ))

    def test_call_only(self):
        call = datetime(2026, 1, 12, 10, 0, tzinfo=dt_tz.utc)
        result = compute(make(pending_call_times=[call]))
        self.assertEqual(result, call + timedelta(hours=24))

    def test_latest_candidate_wins(self):
        call = datetime(2026, 1, 20, 10, 0, tzinfo=dt_tz.utc)
        data = make(
            open_task_due_dates=[date(2026, 1, 12)], pending_call_times=[call]
        )
        self.assertEqual(compute(data), call + timedelta(hours=24))
        data = make(
            open_task_due_dates=[date(2026, 2, 1)], pending_call_times=[call]
        )
        self.assertEqual(compute(data), datetime(2026, 2, 2, 9, 0, tzinfo=TZ))

    def test_completed_action_only_gives_none(self):
        self.assertIsNone(compute(make(has_completed_action=True)))

    def test_pending_work_beats_completed_action(self):
        result = compute(
            make(has_completed_action=True, open_task_due_dates=[date(2026, 1, 12)])
        )
        self.assertEqual(result, datetime(2026, 1, 13, 9, 0, tzinfo=TZ))

    def test_dateless_task_is_ignored(self):
        # The caller drops tasks without a due date; None entries are skipped too.
        self.assertEqual(
            compute(make(open_task_due_dates=[None])), CREATED + timedelta(hours=24)
        )

    def test_deleted_and_converted_give_none(self):
        self.assertIsNone(compute(make(is_deleted=True)))
        self.assertIsNone(compute(make(is_converted=True)))
