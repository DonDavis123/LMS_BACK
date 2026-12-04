import logging

from django.core.management.base import BaseCommand

from src.modules.companies.infrastructure.persistence.active_companies import get_active_company_ids
from src.modules.leads.application.use_cases.reconcile_lead_attention import (
    ReconcileLeadAttentionUseCase,
)
from src.modules.leads.infrastructure.persistence.django_lead_attention_repository import (
    DjangoLeadAttentionRepository,
)

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Recompute the no-action deadline of every lead (backfill / safety net)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--silence-existing",
            action="store_true",
            help="Mark leads already overdue as notified so they do not alert at once.",
        )

    def handle(self, *args, **options):
        silence = options["silence_existing"]
        total = 0
        failed = 0
        for company_id in get_active_company_ids():
            try:
                count = ReconcileLeadAttentionUseCase(
                    DjangoLeadAttentionRepository(company_id=company_id)
                ).execute(silence_existing=silence)
            except Exception:
                logger.exception("Lead attention reconcile failed for company_id=%s", company_id)
                failed += 1
                self.stderr.write(self.style.ERROR(f"Company {company_id}: failed"))
                continue
            total += count
            self.stdout.write(f"Company {company_id}: {count} leads recomputed")
        self.stdout.write(self.style.SUCCESS(f"Leads recomputed: {total}, companies failed: {failed}"))
