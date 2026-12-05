import datetime as dt

from django.utils import timezone
from rest_framework import serializers

from src.modules.shared.presentation.serializer_fields import (
    EmailAddressField,
    PhoneNumberField,
)



class DueDateTimeField(serializers.DateTimeField):
    """A date-time, or a plain date (``YYYY-MM-DD``) meaning the END of that day
    in the server's local time, so the lead is overdue once that day is over."""

    def to_internal_value(self, value):
        if isinstance(value, str) and len(value.strip()) == 10:
            try:
                day = dt.date.fromisoformat(value.strip())
            except ValueError:
                self.fail("invalid", format="YYYY-MM-DD or ISO 8601 date-time")
            return timezone.make_aware(
                dt.datetime.combine(day, dt.time(23, 59, 59)),
                timezone.get_current_timezone(),
            )
        return super().to_internal_value(value)


class UpdateLeadSerializer(serializers.Serializer):

    name = serializers.CharField(
        max_length=255,
        required=False,
    )

    title = serializers.CharField(
        max_length=150,
        required=False,
        allow_blank=True,
        allow_null=True,
    )

    company_name = serializers.CharField(
        max_length=255,
        required=False,
        allow_blank=True,
        allow_null=True,
    )

    email = EmailAddressField(
        required=False,
        allow_blank=True,
        allow_null=True,
    )

    mobile_number = PhoneNumberField(
        required=False,
        allow_blank=True,
        allow_null=True,
    )

    phone = PhoneNumberField(
        required=False,
    )

    # Allowed values are the company's own options (editable by its
    # superadmins), so they are checked per company in the use case rather
    # than against a fixed list here.
    lead_source = serializers.CharField(
        max_length=100,
        required=False,
    )

    lead_status = serializers.CharField(
        max_length=100,
        required=False,
    )

    industry = serializers.CharField(
        max_length=150,
        required=False,
    )

    rating = serializers.CharField(
        max_length=100,
        required=False,
    )

    # Follow-up for the chosen status (only valid together with lead_status).
    status_note = serializers.CharField(
        max_length=1000,
        required=False,
        allow_blank=True,
        allow_null=True,
    )

    next_due_date = DueDateTimeField(
        required=False,
        allow_null=True,
    )

    website = serializers.URLField(
        required=False,
        allow_blank=True,
        allow_null=True,
    )

    number_of_employees = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=0,
    )

    annual_revenue = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=0,
    )

    # Owner can be changed during update
    owner_id = serializers.UUIDField(
        required=False,
    )

    address = serializers.CharField(
        max_length=500,
        required=False,
        allow_blank=True,
        allow_null=True,
    )

    city = serializers.CharField(
        max_length=100,
        required=False,
        allow_blank=True,
        allow_null=True,
    )

    state = serializers.CharField(
        max_length=100,
        required=False,
        allow_blank=True,
        allow_null=True,
    )

    country = serializers.CharField(
        max_length=100,
        required=False,
        allow_blank=True,
        allow_null=True,
    )

    postal_code = serializers.CharField(
        max_length=20,
        required=False,
        allow_blank=True,
        allow_null=True,
    )

    description = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
    )