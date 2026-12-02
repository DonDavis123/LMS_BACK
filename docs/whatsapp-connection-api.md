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
- `is_enabled: true` needs URL and key. The WhatsApp number is optional (a display label only). Enabling makes sure the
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

## Part 2: sync and first import

Same permission as the other company endpoints: an active `SUPERADMIN` of the company. The company always comes
from the logged-in user. A sync needs the connection to exist, be enabled by the operator, not paused, and have a
provider URL and key (otherwise `400` with the usual "not set up" / "not enabled" message). Errors with the key
(`503` encryption not configured, `409` key cannot be decrypted) are as for the operator endpoints.

| Method | URL | Purpose |
| --- | --- | --- |
| POST | `/api/whatsapp/sync-now/` | Sync this company now; returns the sync log |
| GET | `/api/whatsapp/first-import/preview/` | What the first import would do (writes nothing) |
| POST | `/api/whatsapp/first-import/confirm/` | Run the first real import and confirm it; returns the sync log |

**`POST /sync-now/`** is limited to `WHATSAPP_SYNC_NOW_RATE` (default `30/hour`, per user). Until the first import is
confirmed it is a dry run: nothing is stored and the log status is `PREVIEW`. After the first import it imports for
real. Statuses: `PREVIEW`, `SUCCESS`, `PARTIAL` (some rows failed), `FAILED` (provider unreachable or key rejected;
`error_message` is a short fixed text). Response (the same shape as `sync-logs` rows):

```json
{
  "id": "<uuid>",
  "started_at": "2026-12-01T10:00:00Z",
  "finished_at": "2026-12-01T10:00:04Z",
  "status": "SUCCESS",
  "found": 20, "created": 4, "updated": 3,
  "skipped_clients": 2, "possible_merges": 1, "failed": 0,
  "error_message": ""
}
```

`found` counts every row the provider sent; rows without `conversation_id` or `phone_full`, or with an invalid number,
count in `failed`. A second sync while one is running answers `409` `"A sync is already running."`.

**`GET /first-import/preview/`** returns the last preview, or runs a dry run when there is none:

```json
{"found": 20, "would_create": 15, "clients": 3, "possible_merges": 2, "invalid": 0,
 "generated_at": "2026-12-01T10:00:04.123456+00:00"}
```

`409` `"The first import was already confirmed."` once confirmed.

**`POST /first-import/confirm/`** runs a real sync and, unless it `FAILED`, sets `first_import_confirmed_at`. After
that the cron (`docs/whatsapp-sync-cron.md`) keeps the company in sync. A `FAILED` confirm can be retried.
`409` when already confirmed.

How chats are stored (no inbox list/approve/reject yet, that is Part 3):

- Numbers are matched on their last 10 digits (like the duplicate checks). A number that belongs to a **contact or account**
  is stored as `CLIENT` and consumes no lead number.
- A number that belongs to a **lead** is stored as `PENDING` with `matched_record_type="lead"` (a possible merge).
- New non-client chats get the next numbers of the connection: `temp_name = "<name_prefix> 0001"`. Numbers are never
  reused.
- A chat already stored only gets a **newer** `last_message` / `last_message_at`; its state, first message and any
  lead are never touched.
