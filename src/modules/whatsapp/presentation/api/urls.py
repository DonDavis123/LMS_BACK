from django.urls import path

from .views.company_sync import (
    WhatsappFirstImportConfirmView,
    WhatsappFirstImportPreviewView,
    WhatsappSyncNowView,
)
from .views.company_whatsapp import WhatsappConnectionView, WhatsappSyncLogsView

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
]
