import uuid

from django.conf import settings
from django.db import models


class DjangoSavedFilterModel(models.Model):
    """The filters one user last applied on one screen."""

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    company = models.ForeignKey(
        "companies.DjangoCompanyModel",
        on_delete=models.CASCADE,
        related_name="+",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="+",
    )

    # Which screen / feature, e.g. "leads" / "contacts".
    scope = models.CharField(max_length=50)
    filters = models.JSONField(default=dict)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "saved_filters"
        ordering = ["scope"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "scope"],
                name="uniq_saved_filter_user_scope",
            ),
        ]
        indexes = [
            models.Index(
                fields=["company", "user"],
                name="saved_filter_lookup_idx",
            ),
        ]

    def __str__(self):
        return f"{self.user_id}: {self.scope}"
