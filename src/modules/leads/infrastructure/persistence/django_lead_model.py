import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.contrib.postgres.indexes import GinIndex, OpClass
from django.db.models.functions import Upper


class DjangoLeadModel(models.Model):

    class LeadSource(models.TextChoices):
        NONE = "None", "None"
        ADVERTISEMENT = "Advertisement", "Advertisement"
        COLD_CALL = "Cold Call", "Cold Call"
        EMPLOYEE_REFERRAL = "Employee Referral", "Employee Referral"
        EXTERNAL_REFERRAL = "External Referral", "External Referral"
        ONLINE_STORE = "Online Store", "Online Store"
        PARTNER = "Partner", "Partner"
        PUBLIC_RELATIONS = "Public Relations", "Public Relations"
        SALES_EMAIL_ALIAS = "Sales Email Alias", "Sales Email Alias"
        SEMINAR_PARTNER = "Seminar Partner", "Seminar Partner"
        INTERNAL_SEMINAR = "Internal Seminar", "Internal Seminar"
        TRADE_SHOW = "Trade Show", "Trade Show"
        WEB_DOWNLOAD = "Web Download", "Web Download"
        WEB_RESEARCH = "Web Research", "Web Research"
        CHAT = "Chat", "Chat"
        X_TWITTER = "X (Twitter)", "X (Twitter)"
        FACEBOOK = "Facebook", "Facebook"
        OTHER = "Other", "Other"

    class LeadStatus(models.TextChoices):
        NONE = "None", "None"
        ATTEMPTED_TO_CONTACT = (
            "Attempted to Contact",
            "Attempted to Contact",
        )
        CONTACT_IN_FUTURE = (
            "Contact in Future",
            "Contact in Future",
        )
        CONTACTED = "Contacted", "Contacted"
        JUNK_LEAD = "Junk Lead", "Junk Lead"
        LOST_LEAD = "Lost Lead", "Lost Lead"
        NOT_CONTACTED = "Not Contacted", "Not Contacted"
        PRE_QUALIFIED = "Pre-Qualified", "Pre-Qualified"
        NOT_QUALIFIED = "Not Qualified", "Not Qualified"
        CLOSED = "Closed", "Closed"

    class LeadIndustry(models.TextChoices):
        NONE = "None", "None"
        ASP = (
            "ASP (Application Service Provider)",
            "ASP (Application Service Provider)",
        )
        DATA_TELECOM_OEM = (
            "Data/Telecom OEM",
            "Data/Telecom OEM",
        )
        ERP_ENTERPRISE_RESOURCE_PLANNING = (
            "ERP (Enterprise Resource Planning)",
            "ERP (Enterprise Resource Planning)",
        )
        GOVERNMENT_MILITARY = (
            "Government/Military",
            "Government/Military",
        )
        LARGE_ENTERPRISE = (
            "Large Enterprise",
            "Large Enterprise",
        )
        MANAGEMENT = "Management", "Management"
        ISV = "ISV", "ISV"
        MSP = (
            "MSP (Management Service Provider)",
            "MSP (Management Service Provider)",
        )
        NETWORK_EQUIPMENT_ENTERPRISE = (
            "Network Equipment Enterprise",
            "Network Equipment Enterprise",
        )
        NON_MANAGEMENT_ISV = (
            "Non-management ISV",
            "Non-management ISV",
        )
        OPTICAL_NETWORKING = (
            "Optical Networking",
            "Optical Networking",
        )
        SERVICE_PROVIDER = (
            "Service Provider",
            "Service Provider",
        )
        SMALL_MEDIUM_ENTERPRISE = (
            "Small/Medium Enterprise",
            "Small/Medium Enterprise",
        )
        STORAGE_EQUIPMENT = (
            "Storage Equipment",
            "Storage Equipment",
        )
        STORAGE_SERVICE_PROVIDER = (
            "Storage Service Provider",
            "Storage Service Provider",
        )
        SYSTEMS_INTEGRATOR = (
            "Systems Integrator",
            "Systems Integrator",
        )
        WIRELESS_INDUSTRY = (
            "Wireless Industry",
            "Wireless Industry",
        )
        ERP = "ERP", "ERP"
        MANAGEMENT_ISV = "Management ISV", "Management ISV"

    class LeadRating(models.TextChoices):
        NONE = "None", "None"
        ACQUIRED = "Acquired", "Acquired"
        ACTIVE = "Active", "Active"
        MARKET_FAILED = "Market Failed", "Market Failed"
        PROJECT_CANCELLED = (
            "Project Cancelled",
            "Project Cancelled",
        )
        SHUT_DOWN = "Shut Down", "Shut Down"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    # Basic information

    name = models.CharField(
        max_length=255,
    )

    title = models.CharField(
        max_length=150,
        blank=True,
        null=True,
    )

    company_name = models.CharField(
        max_length=255,
        blank=True,
        null=True,
    )

    email = models.EmailField(
        blank=True,
        null=True,
    )

    mobile_number = models.CharField(
        max_length=20,
        blank=True,
        null=True,
    )

    phone = models.CharField(
        max_length=20,
        blank=True,
        null=True,
    )

    # Lead information

    # The allowed values for these four fields are each company's own
    # options (see the picklists module), so they are not fixed `choices`.
    # The enums above are only the built-in defaults.
    lead_source = models.CharField(
        max_length=100,
        default=LeadSource.NONE,
    )

    lead_status = models.CharField(
        max_length=100,
        default=LeadStatus.NONE,
    )

    industry = models.CharField(
        max_length=150,
        default=LeadIndustry.NONE,
    )

    rating = models.CharField(
        max_length=100,
        default=LeadRating.NONE,
    )

    # Business information

    website = models.URLField(
        blank=True,
        null=True,
    )

    number_of_employees = models.PositiveIntegerField(
        blank=True,
        null=True,
    )

    annual_revenue = models.PositiveBigIntegerField(
        blank=True,
        null=True,
    )

    # Ownership

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="leads",
    )

    # Address

    address = models.CharField(
        max_length=500,
        blank=True,
        null=True,
    )

    city = models.CharField(
        max_length=100,
        blank=True,
        null=True,
    )

    state = models.CharField(
        max_length=100,
        blank=True,
        null=True,
    )

    country = models.CharField(
        max_length=100,
        blank=True,
        null=True,
    )

    postal_code = models.CharField(
        max_length=20,
        blank=True,
        null=True,
    )

    # Additional information

    description = models.TextField(
        blank=True,
        null=True,
    )

    # Backend controlled lifecycle

    is_deleted = models.BooleanField(
        default=False,
    )

    is_converted = models.BooleanField(
        default=False,
    )

    # Backend controlled timestamps

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    company = models.ForeignKey(
        "companies.DjangoCompanyModel",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        db_index=True,
    )

    # Set when the lead was created by a bulk import; lets undo find it.
    import_job = models.ForeignKey(
        "leads.LeadImportJob",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="leads",
        db_index=True,
    )

    # WhatsApp holding inbox (see the whatsapp module). Set only when a lead
    # is approved from a WhatsApp chat; never written through the lead API.
    whatsapp_conversation_id = models.CharField(
        max_length=64,
        null=True,
        blank=True,
        db_index=True,
    )

    first_contacted_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    # True while the lead still carries a temporary generated name.
    name_pending = models.BooleanField(
        default=False,
    )

    # When to alert the owner that this lead has no follow-up (None = never).
    # Maintained by the lead attention repository / signals, never by save().
    next_action_due_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    # Follow-up chosen together with the last status change: a note and the
    # date the lead should be followed up by. The due date replaces the
    # default "no action" deadline. Maintained by the lead repository's
    # set_status_follow_up(), never by save().
    status_follow_up_note = models.TextField(
        null=True,
        blank=True,
    )
    status_follow_up_due_at = models.DateTimeField(
        null=True,
        blank=True,
    )
    # When the follow-up was recorded; later calls/tasks/emails satisfy it.
    status_follow_up_set_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    # The deadline value already notified; a changed deadline re-arms the alert.
    next_action_notified_for = models.DateTimeField(
        null=True,
        blank=True,
    )

    class Meta:
        db_table = "leads"
        indexes = [
            # Serves the "which leads are due now" scan.
            models.Index(
                fields=["company", "next_action_due_at"],
                condition=Q(next_action_due_at__isnull=False),
                name="leads_next_action_idx",
            ),
            # Serves the dashboard aggregates (company + open leads, by date).
            models.Index(
                fields=["company", "is_deleted", "is_converted", "created_at"],
                name="leads_dashboard_idx",
            ),
            # List filters / sorts (see migration 0012_lead_list_indexes).
            models.Index(
                fields=["company", "is_deleted", "is_converted", "owner"],
                name="leads_co_owner_idx",
            ),
            models.Index(
                fields=["company", "is_deleted", "is_converted", "lead_status"],
                name="leads_co_status_idx",
            ),
            models.Index(
                fields=["company", "is_deleted", "is_converted", "lead_source"],
                name="leads_co_source_idx",
            ),
            # Search / "contains" filters on name (UPPER(...) is what the
            # case-insensitive lookups query; see migration 0013_lead_search_trigram_indexes).
            GinIndex(
                OpClass(Upper("name"), name="gin_trgm_ops"),
                name="leads_name_trgm_idx",
            ),
            # Search / "contains" filters on email (UPPER(...) is what the
            # case-insensitive lookups query; see migration 0013_lead_search_trigram_indexes).
            GinIndex(
                OpClass(Upper("email"), name="gin_trgm_ops"),
                name="leads_email_trgm_idx",
            ),
            # Search / "contains" filters on company_name (UPPER(...) is what the
            # case-insensitive lookups query; see migration 0013_lead_search_trigram_indexes).
            GinIndex(
                OpClass(Upper("company_name"), name="gin_trgm_ops"),
                name="leads_company_trgm_idx",
            ),
        ]

    def __str__(self):
        return self.name