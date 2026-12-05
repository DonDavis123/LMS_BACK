from datetime import date, datetime, timedelta, timezone as dt_tz
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase

from src.modules.leads.domain.services.lead_attention_policy import (
    DEFAULT_EXCLUDED_STATUSES,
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
        last_action_at=None,
    )
    values.update(overrides)
    return LeadAttentionInput(**values)


def compute(data, **kwargs):
    kwargs.setdefault("excluded_statuses", DEFAULT_EXCLUDED_STATUSES)
    return compute_next_action_due_at(data, tz=TZ, **kwargs)


class LeadAttentionPolicyTests(SimpleTestCase):
    def test_excluded_statuses_never_alert(self):
        for status in ("Junk Lead", "Lost Lead", "Not Qualified", "Closed"):
            self.assertIsNone(compute(make(lead_status=status)), status)

    def test_excluded_status_ignores_case_and_spaces(self):
        for status in ("  junk lead ", "LOST LEAD", "nOt QuAlIfIeD", "\tClosed\n"):
            self.assertIsNone(compute(make(lead_status=status)), status)

    def test_company_defined_excluded_status(self):
        data = make(lead_status=" On Hold ")
        self.assertIsNone(compute(data, excluded_statuses=frozenset({"on hold"})))
        self.assertIsNotNone(compute(data, excluded_statuses=frozenset()))

    def test_untouched_lead_uses_created_plus_default(self):
        self.assertEqual(compute(make()), CREATED + timedelta(hours=24))

    def test_custom_no_action_hours(self):
        self.assertEqual(
            compute(make(), no_action_hours=48), CREATED + timedelta(hours=48)
        )

    def test_task_only(self):
        result = compute(make(open_task_due_dates=[date(2026, 1, 12)]))
        self.assertEqual(result, datetime(2026, 1, 13, 9, 0, tzinfo=TZ))

    def test_call_only(self):
        call = datetime(2026, 1, 12, 10, 0, tzinfo=dt_tz.utc)
        result = compute(make(pending_call_times=[call]))
        self.assertEqual(result, call + timedelta(hours=24))

    def test_earliest_candidate_wins(self):
        call = datetime(2026, 1, 20, 10, 0, tzinfo=dt_tz.utc)
        data = make(
            open_task_due_dates=[date(2026, 1, 12)], pending_call_times=[call]
        )
        self.assertEqual(compute(data), datetime(2026, 1, 13, 9, 0, tzinfo=TZ))
        data = make(
            open_task_due_dates=[date(2026, 2, 1)], pending_call_times=[call]
        )
        self.assertEqual(compute(data), call + timedelta(hours=24))

    def test_status_follow_up_due_date_is_used_as_is(self):
        last = datetime(2026, 1, 11, 8, 0, tzinfo=dt_tz.utc)
        due = datetime(2026, 1, 15, 17, 30, tzinfo=dt_tz.utc)
        result = compute(make(last_action_at=last, status_follow_up_due_at=due))
        self.assertEqual(result, due)

    def test_status_follow_up_competes_with_planned_work_earliest_wins(self):
        due = datetime(2026, 1, 15, 17, 30, tzinfo=dt_tz.utc)
        data = make(
            status_follow_up_due_at=due, open_task_due_dates=[date(2026, 1, 12)]
        )
        self.assertEqual(compute(data), datetime(2026, 1, 13, 9, 0, tzinfo=TZ))

    def test_status_follow_up_ignored_for_excluded_status(self):
        due = datetime(2026, 1, 15, 17, 30, tzinfo=dt_tz.utc)
        self.assertIsNone(
            compute(make(lead_status="Closed", status_follow_up_due_at=due))
        )

    def test_action_only_with_stale_off_gives_none(self):
        last = datetime(2026, 1, 11, 8, 0, tzinfo=dt_tz.utc)
        self.assertIsNone(compute(make(last_action_at=last)))

    def test_action_only_with_stale_days(self):
        last = datetime(2026, 1, 11, 8, 0, tzinfo=dt_tz.utc)
        self.assertEqual(
            compute(make(last_action_at=last), stale_days=7), last + timedelta(days=7)
        )

    def test_pending_work_beats_last_action(self):
        last = datetime(2026, 1, 11, 8, 0, tzinfo=dt_tz.utc)
        result = compute(
            make(last_action_at=last, open_task_due_dates=[date(2026, 1, 12)]),
            stale_days=1,
        )
        self.assertEqual(result, datetime(2026, 1, 13, 9, 0, tzinfo=TZ))

    def test_dateless_task_is_ignored(self):
        # The repository drops tasks without a due date; None entries are skipped too.
        self.assertEqual(
            compute(make(open_task_due_dates=[None])), CREATED + timedelta(hours=24)
        )

    def test_deleted_and_converted_give_none(self):
        self.assertIsNone(compute(make(is_deleted=True)))
        self.assertIsNone(compute(make(is_converted=True)))
