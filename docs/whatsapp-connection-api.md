# WhatsApp connection API (Part 1: schema + connection management)

Each company connects its own WhatsApp provider account. Part 1 only stores
and manages the connection; syncing chats, the holding inbox and approving
chats into Leads come in later parts.

The provider API key is **never returned or logged**. Responses only carry
`has_key`. It is stored encrypted (Fernet, env `WHATSAPP_ENCRYPTION_KEY`) plus
a sha256 fingerprint that is UNIQUE, so one provider key can link to one
company only.

## Operator (platform superadmin)

All errors: `{"detail": "..."}`. 404 unknown company, 400 validation, 503 if
`WHATSAPP_ENCRYPTION_KEY` is not set, 409 if a stored key cannot be decrypted.

| Method | URL | Purpose |
| --- | --- | --- |
| GET | `/api/platform/companies/<id>/whatsapp/` | Current connection (defaults if none yet) |
| PUT | `/api/platform/companies/<id>/whatsapp/` | Set URL / key / number / enable |
| POST | `/api/platform/companies/<id>/whatsapp/test/` | Test the saved key (rate limited) |
| POST | `/api/platform/companies/<id>/whatsapp/rotate-key/` | Replace the key (rate limited) |

`PUT` body (all optional, only sent fields change):

```json
{
  "provider_base_url": "https://provider.example.com",
  "api_key": "…",
  "whatsapp_number": "+919876543210",
  "is_enabled": true
}
```

- `provider_base_url`: http(s) only; localhost and private IPs are refused.
- `api_key`: only accepted while no key is set. To replace it use `rotate-key`
  (`{"api_key": "…"}`). A key already linked to another company is refused with
  `"This API key is already linked to another company."`.
- `is_enabled: true` needs URL, key and number. Enabling makes sure the
  company's **Lead Source** picklist contains the connection's `lead_source`
  (default `WhatsApp`); existing options are never changed.

`test` calls `GET {base}/api/external/whatsapp-leads/?page=1` with header
`x-api-key` (10 s timeout, no redirects) and returns only:

```json
{"ok": true, "total_chats": 12, "message": "Connection works."}
```

Audit log actions (platform audit log, no secrets in metadata):
`WHATSAPP_CONNECTION_UPDATED`, `WHATSAPP_CONNECTION_TESTED`, `WHATSAPP_KEY_ROTATED`.

## Company superadmin

Only an active `SUPERADMIN` of the company (same check as lead capture). The
company always comes from the logged-in user, never from the body.

| Method | URL | Purpose |
| --- | --- | --- |
| GET | `/api/whatsapp/connection/` | Connection settings (no URL, no key) |
| PUT | `/api/whatsapp/connection/` | Change assignment and defaults |
| GET | `/api/whatsapp/sync-logs/` | Last 50 sync logs, newest first |

`PUT` body (all optional):

```json
{
  "assignment_mode": "SINGLE_OWNER",
  "single_owner_id": "<user uuid>",
  "rotation_owner_ids": ["<user uuid>", "<user uuid>"],
  "default_status": "Not Contacted",
  "lead_source": "WhatsApp",
  "name_prefix": "WhatsApp Lead",
  "is_paused": false
}
```

- Owners must be active `ADMIN` / `SUPERADMIN` users of the same company.
  Changing the rotation order resets the "next owner" pointer.
- `default_status` must be one of the company's Lead Status options; blank
  clears it.
- `is_paused` only works while the operator has enabled WhatsApp.
- Everything needs the operator to have created the connection first
  (otherwise 400).

Response fields: `is_enabled, is_paused, is_running, whatsapp_number, has_key,
lead_source, default_status, assignment_mode, single_owner, rotation_owners,
is_configured, name_prefix, next_lead_number, first_import_confirmed_at,
last_sync_at, last_sync_status, last_sync_summary, created_at, updated_at`
(the operator view also has `provider_base_url`).

## Leads

Lead list/detail gain read-only `name_pending`; detail also has
`whatsapp_conversation_id` and `first_contacted_at`. They cannot be set
through the lead API.
