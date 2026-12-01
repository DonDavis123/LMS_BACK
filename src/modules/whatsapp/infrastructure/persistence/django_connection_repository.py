from datetime import datetime, timedelta
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.utils import timezone

from src.modules.whatsapp.application.interfaces.connection_repository import (
    KeyAlreadyLinkedError,
    WhatsappConnectionRepository,
)
from src.modules.whatsapp.domain.entities.whatsapp_connection import (
    AssignmentMode,
    ConnectionOwner,
    WhatsappConnection,
)
from src.modules.whatsapp.infrastructure.persistence.django_whatsapp_models import (
    DjangoWhatsappConnectionModel,
    DjangoWhatsappRotationOwnerModel,
    DjangoWhatsappSyncLogModel,
)

_SYNC_LOG_FIELDS = (
    "id",
    "started_at",
    "finished_at",
    "status",
    "found",
    "created",
    "updated",
    "skipped_clients",
    "possible_merges",
    "failed",
    "error_message",
)


class DjangoWhatsappConnectionRepository(WhatsappConnectionRepository):
    def __init__(self, company_id: UUID):
        if company_id is None:
            raise ValueError("company_id is required.")
        self._company_id = company_id

    def _queryset(self):
        # Every query is pinned to this company: that is the tenant boundary.
        return DjangoWhatsappConnectionModel.objects.filter(
            company_id=self._company_id
        ).select_related("single_owner")

    # ----------------------------------------------------------------- reads

    def get(self) -> WhatsappConnection | None:
        model = self._queryset().first()
        return self._to_domain(model) if model else None

    def get_for_update(self) -> WhatsappConnection | None:
        # select_for_update cannot lock the nullable single_owner join.
        model = (
            DjangoWhatsappConnectionModel.objects.select_for_update()
            .filter(company_id=self._company_id)
            .first()
        )
        return self._to_domain(self._queryset().get(pk=model.pk)) if model else None

    def fingerprint_used_by_other_company(self, fingerprint: str) -> bool:
        return (
            DjangoWhatsappConnectionModel.objects.filter(
                api_key_fingerprint=fingerprint
            )
            .exclude(company_id=self._company_id)
            .exists()
        )

    def list_sync_logs(self, limit: int = 50) -> list[dict]:
        rows = (
            DjangoWhatsappSyncLogModel.objects.filter(company_id=self._company_id)
            .order_by("-started_at", "-id")
            .values(*_SYNC_LOG_FIELDS)[:limit]
        )
        return list(rows)

    # ---------------------------------------------------------------- writes

    def save(self, connection: WhatsappConnection) -> WhatsappConnection:
        defaults = {
            "is_enabled": connection.is_enabled,
            "is_paused": connection.is_paused,
            "provider_base_url": connection.provider_base_url,
            "api_key_encrypted": connection.api_key_encrypted,
            "api_key_fingerprint": connection.api_key_fingerprint or None,
            "whatsapp_number": connection.whatsapp_number,
            "lead_source": connection.lead_source,
            "default_status": connection.default_status,
            "assignment_mode": connection.assignment_mode.value,
            "single_owner_id": (
                connection.single_owner.id if connection.single_owner else None
            ),
            "last_assigned_position": connection.last_assigned_position,
            "name_prefix": connection.name_prefix,
        }
        try:
            # A savepoint, so a unique-key clash does not poison the caller's
            # transaction.
            with transaction.atomic():
                model, _ = DjangoWhatsappConnectionModel.objects.update_or_create(
                    # Always the repository's own company, never the entity's.
                    company_id=self._company_id,
                    defaults=defaults,
                )
                self._replace_rotation(model, connection)
        except IntegrityError:
            if connection.api_key_fingerprint and self.fingerprint_used_by_other_company(
                connection.api_key_fingerprint
            ):
                raise KeyAlreadyLinkedError() from None
            raise

        return self._to_domain(self._queryset().get(pk=model.pk))

    @staticmethod
    def _replace_rotation(
        model: DjangoWhatsappConnectionModel, connection: WhatsappConnection
    ) -> None:
        wanted = [(owner.id, owner.position) for owner in connection.rotation_owners]
        current = list(
            DjangoWhatsappRotationOwnerModel.objects.filter(
                connection=model
            ).values_list("user_id", "position")
        )
        if sorted(current) == sorted(wanted):
            return
        DjangoWhatsappRotationOwnerModel.objects.filter(connection=model).delete()
        DjangoWhatsappRotationOwnerModel.objects.bulk_create(
            [
                DjangoWhatsappRotationOwnerModel(
                    connection=model, user_id=user_id, position=position
                )
                for user_id, position in wanted
            ]
        )

    # ------------------------------------------------------- sync (Part 2)
    # Targeted writes pinned to this company. save() never touches these
    # columns, so a settings edit cannot overwrite a running sync.

    def try_acquire_sync_lease(self, max_age_minutes: int = 10) -> bool:
        now = timezone.now()
        stale_before = now - timedelta(minutes=max_age_minutes)
        rows = DjangoWhatsappConnectionModel.objects.filter(
            Q(sync_started_at__isnull=True) | Q(sync_started_at__lt=stale_before),
            company_id=self._company_id,
        ).update(sync_started_at=now)
        return rows == 1

    def release_sync_lease(self) -> None:
        DjangoWhatsappConnectionModel.objects.filter(
            company_id=self._company_id
        ).update(sync_started_at=None)

    def allocate_lead_numbers(self, count: int) -> int:
        if count < 0:
            raise ValueError("count cannot be negative.")
        model = DjangoWhatsappConnectionModel.objects.select_for_update().get(
            company_id=self._company_id
        )
        first = model.next_lead_number
        if count:
            DjangoWhatsappConnectionModel.objects.filter(pk=model.pk).update(
                next_lead_number=F("next_lead_number") + count
            )
        return first

    def record_sync_result(self, status: str, summary: dict, at: datetime) -> None:
        DjangoWhatsappConnectionModel.objects.filter(
            company_id=self._company_id
        ).update(last_sync_status=status, last_sync_summary=summary, last_sync_at=at)

    def confirm_first_import(self, at: datetime) -> None:
        DjangoWhatsappConnectionModel.objects.filter(
            company_id=self._company_id
        ).update(first_import_confirmed_at=at)

    def add_sync_log(
        self,
        *,
        status: str,
        found: int,
        created: int,
        updated: int,
        skipped_clients: int,
        possible_merges: int,
        failed: int,
        error_message: str,
        started_at: datetime,
        finished_at: datetime,
    ) -> dict:
        connection_id = DjangoWhatsappConnectionModel.objects.values_list(
            "id", flat=True
        ).get(company_id=self._company_id)
        log = DjangoWhatsappSyncLogModel.objects.create(
            # Always the repository's own company.
            company_id=self._company_id,
            connection_id=connection_id,
            status=status,
            found=found,
            created=created,
            updated=updated,
            skipped_clients=skipped_clients,
            possible_merges=possible_merges,
            failed=failed,
            error_message=error_message,
            started_at=started_at,
            finished_at=finished_at,
        )
        return {name: getattr(log, name) for name in _SYNC_LOG_FIELDS}

    def set_last_assigned_position(self, position: int) -> None:
        DjangoWhatsappConnectionModel.objects.filter(
            company_id=self._company_id
        ).update(last_assigned_position=position)

    # --------------------------------------------------------------- mapping

    @staticmethod
    def _to_domain(model: DjangoWhatsappConnectionModel) -> WhatsappConnection:
        entries = (
            DjangoWhatsappRotationOwnerModel.objects.filter(connection=model)
            .select_related("user")
            .order_by("position")
        )
        single = model.single_owner
        return WhatsappConnection(
            company_id=model.company_id,
            id=model.id,
            is_enabled=model.is_enabled,
            is_paused=model.is_paused,
            provider_base_url=model.provider_base_url,
            api_key_encrypted=model.api_key_encrypted,
            api_key_fingerprint=model.api_key_fingerprint,
            whatsapp_number=model.whatsapp_number,
            lead_source=model.lead_source,
            default_status=model.default_status,
            assignment_mode=AssignmentMode(model.assignment_mode),
            single_owner=(
                ConnectionOwner(id=single.id, name=single.name) if single else None
            ),
            rotation_owners=[
                ConnectionOwner(id=e.user_id, name=e.user.name, position=e.position)
                for e in entries
            ],
            last_assigned_position=model.last_assigned_position,
            name_prefix=model.name_prefix,
            next_lead_number=model.next_lead_number,
            first_import_confirmed_at=model.first_import_confirmed_at,
            last_sync_at=model.last_sync_at,
            last_sync_status=model.last_sync_status,
            last_sync_summary=model.last_sync_summary or {},
            sync_started_at=model.sync_started_at,
            created_at=model.created_at,
            updated_at=model.updated_at,
        )
