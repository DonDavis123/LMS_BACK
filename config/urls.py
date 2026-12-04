from django.contrib import admin
from django.urls import include, path

from src.modules.leads.presentation.api.views.lead_alert_settings import (
    LeadAlertSettingsView,
)
from src.modules.leads.presentation.api.views.lead_attention_cron import (
    LeadAttentionCronReconcileView,
)
from src.modules.notifications.presentation.api.views.notification_cron import (
    NotificationCronProcessView,
)
from src.modules.whatsapp.presentation.api.views.whatsapp_cron import (
    WhatsappCronSyncView,
)



urlpatterns = [
    path("admin/", admin.site.urls),

    path(
        "api/auth/",
        include("src.modules.authentication.presentation.api.urls"),
    ),

     path(
        "api/",
        include(
            "src.modules.users.presentation.api.urls"
        ),
    ),

    path(
        "api/platform/companies/",
        include("src.modules.companies.presentation.api.urls"),
    ),

    path(
        "api/platform/companies/",
        include("src.modules.whatsapp.presentation.api.platform_urls"),
    ),

    path(
        "api/platform/",
        include("src.modules.companies.presentation.api.platform_urls"),
    ),

    path(
        "api/validate/",
        include("src.modules.shared.presentation.urls"),
    ),

    path(
        "api/leads/",
        include("src.modules.leads.presentation.api.urls"),
    ),

    path(
      "api/accounts/",
      include("src.modules.accounts.presentation.api.urls"),
),
    path(
        "api/contacts/",
        include("src.modules.contacts.presentation.api.urls"),
    ),
    path(
        "api/tasks/",
        include("src.modules.tasks.presentation.api.urls"),
    ),
    path(
        "api/deals/",
        include("src.modules.deals.presentation.api.urls"),
    ),
    path(
        "api/calls/",
        include("src.modules.calls.presentation.api.urls"),
    ),
    path(
        "api/dashboard/",
        include("src.modules.dashboard.presentation.api.urls"),
    ),
    path(
        "api/timeline/",
        include("src.modules.timeline.presentation.api.urls"),
    ),
    path(
        "api/integrations/google/",
        include("src.modules.google_integration.presentation.api.urls"),
    ),
    path(
        "api/meetings/",
        include("src.modules.meetings.presentation.api.urls"),
    ),

    path(
        "api/reminders/",
        include("src.modules.reminders.presentation.api.urls"),
    ),
    path(
        "api/calendar/",
        include("src.modules.calendar.presentation.api.urls"),
    ),
    path(
        "api/internal/notifications/process/",
        NotificationCronProcessView.as_view(),
        name="notification-cron-process",
    ),
    path(
        "api/internal/leads/reconcile-attention/",
        LeadAttentionCronReconcileView.as_view(),
        name="lead-attention-cron-reconcile",
    ),
    path(
        "api/settings/lead-alerts/",
        LeadAlertSettingsView.as_view(),
        name="lead-alert-settings",
    ),
    path(
        "api/internal/whatsapp/sync/",
        WhatsappCronSyncView.as_view(),
        name="whatsapp-cron-sync",
    ),

    path(
        "api/notifications/",
        include("src.modules.notifications.presentation.api.urls"),
    ),

    path(
        "api/picklists/",
        include("src.modules.picklists.presentation.api.urls"),
    ),

    path(
        "api/saved-filters/",
        include("src.modules.saved_filters.presentation.api.urls"),
    ),

    path(
        "api/exports/",
        include("src.modules.exports.presentation.api.urls"),
    ),

    path(
        "api/mail/",
        include("src.modules.mailing.presentation.api.urls"),
    ),

    path(
        "api/email-activity/",
        include("src.modules.email_activity.presentation.api.urls"),
    ),

    path(
        "api/lead-capture/",
        include("src.modules.lead_capture.presentation.api.urls"),
    ),

    path(
        "api/whatsapp/",
        include("src.modules.whatsapp.presentation.api.urls"),
    ),

    path(
        "api/public/lead-forms/",
        include("src.modules.lead_capture.presentation.api.public_urls"),
    ),

]
