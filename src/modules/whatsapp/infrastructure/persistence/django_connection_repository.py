from uuid import UUID

from django.db import IntegrityError, transaction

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
            created_at=model.created_at,
            updated_at=model.updated_at,
        )
