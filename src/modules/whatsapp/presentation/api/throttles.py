"""Rate limits for the WhatsApp actions that call out or change the key.

Same style as src/modules/shared/presentation/throttles.py: opted in per view,
POST only, rate read from REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"], fails open.
"""

from src.modules.shared.presentation.throttles import _UserThrottle


class WhatsappTestThrottle(_UserThrottle):
    scope = "whatsapp_connection_test"


class WhatsappRotateKeyThrottle(_UserThrottle):
    scope = "whatsapp_key_rotate"


class WhatsappSyncNowThrottle(_UserThrottle):
    scope = "whatsapp_sync_now"
