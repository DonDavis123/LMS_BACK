from src.modules.users.presentation.permissions.is_superadmin import IsSuperAdmin


class IsWhatsappManager(IsSuperAdmin):
    """Company SUPERADMIN only (reuses the users module's role check)."""

    message = "Only company superadmins can manage the WhatsApp connection."
