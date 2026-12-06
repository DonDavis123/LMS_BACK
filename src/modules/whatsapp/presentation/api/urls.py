from django.urls import path

from .views.bulk_inbox import (
    InboxBulkExecuteView,
    InboxBulkPreviewView,
    InboxBulkUndoView,
)
from .views.company_sync import (
    WhatsappFirstImportConfirmView,
    WhatsappFirstImportPreviewView,
    WhatsappSyncNowView,
)
from .views.company_whatsapp import WhatsappConnectionView, WhatsappSyncLogsView
from .views.inbox import (
    InboxApproveView,
    InboxDetailView,
    InboxKeywordsView,
    InboxListView,
    InboxMergeView,
    InboxRejectView,
    InboxRestoreView,
    InboxSummaryView,
)

urlpatterns = [
    path("connection/", WhatsappConnectionView.as_view(), name="whatsapp-connection"),
    path("sync-logs/", WhatsappSyncLogsView.as_view(), name="whatsapp-sync-logs"),
    path("sync-now/", WhatsappSyncNowView.as_view(), name="whatsapp-sync-now"),
    path(
        "first-import/preview/",
        WhatsappFirstImportPreviewView.as_view(),
        name="whatsapp-first-import-preview",
    ),
    path(
        "first-import/confirm/",
        WhatsappFirstImportConfirmView.as_view(),
        name="whatsapp-first-import-confirm",
    ),
    # Inbox (Part 3). bulk/..., keywords/ and summary/ BEFORE <uuid:chat_id>/ routes.
    path("inbox/", InboxListView.as_view(), name="whatsapp-inbox"),
    path("inbox/summary/", InboxSummaryView.as_view(), name="whatsapp-inbox-summary"),
    path(
        "inbox/keywords/",
        InboxKeywordsView.as_view(),
        name="whatsapp-inbox-keywords",
    ),
    path(
        "inbox/bulk/preview/",
        InboxBulkPreviewView.as_view(),
        name="whatsapp-inbox-bulk-preview",
    ),
    path(
        "inbox/bulk/execute/",
        InboxBulkExecuteView.as_view(),
        name="whatsapp-inbox-bulk-execute",
    ),
    path(
        "inbox/bulk/<uuid:batch_id>/undo/",
        InboxBulkUndoView.as_view(),
        name="whatsapp-inbox-bulk-undo",
    ),
    path("inbox/<uuid:chat_id>/", InboxDetailView.as_view(), name="whatsapp-inbox-detail"),
    path(
        "inbox/<uuid:chat_id>/approve/",
        InboxApproveView.as_view(),
        name="whatsapp-inbox-approve",
    ),
    path(
        "inbox/<uuid:chat_id>/reject/",
        InboxRejectView.as_view(),
        name="whatsapp-inbox-reject",
    ),
    path(
        "inbox/<uuid:chat_id>/merge/",
        InboxMergeView.as_view(),
        name="whatsapp-inbox-merge",
    ),
    path(
        "inbox/<uuid:chat_id>/restore/",
        InboxRestoreView.as_view(),
        name="whatsapp-inbox-restore",
    ),
]
