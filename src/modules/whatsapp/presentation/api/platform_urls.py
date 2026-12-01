from django.urls import path

from .views.platform_whatsapp import (
    PlatformWhatsappConnectionView,
    PlatformWhatsappRotateKeyView,
    PlatformWhatsappTestView,
)

# Mounted under api/platform/companies/ (see config/urls.py).
urlpatterns = [
    path(
        "<uuid:company_id>/whatsapp/",
        PlatformWhatsappConnectionView.as_view(),
        name="platform-company-whatsapp",
    ),
    path(
        "<uuid:company_id>/whatsapp/test/",
        PlatformWhatsappTestView.as_view(),
        name="platform-company-whatsapp-test",
    ),
    path(
        "<uuid:company_id>/whatsapp/rotate-key/",
        PlatformWhatsappRotateKeyView.as_view(),
        name="platform-company-whatsapp-rotate-key",
    ),
]
