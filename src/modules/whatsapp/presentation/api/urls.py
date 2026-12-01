from django.urls import path

from .views.company_whatsapp import WhatsappConnectionView, WhatsappSyncLogsView

urlpatterns = [
    path("connection/", WhatsappConnectionView.as_view(), name="whatsapp-connection"),
    path("sync-logs/", WhatsappSyncLogsView.as_view(), name="whatsapp-sync-logs"),
]
