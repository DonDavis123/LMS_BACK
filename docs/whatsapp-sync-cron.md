# WhatsApp Sync Cron Endpoint

An external scheduler triggers the sync of every company's WhatsApp provider chats into the holding table
(`whatsapp_chats`) over HTTPS.

## Endpoint

```text
POST /api/internal/whatsapp/sync/
```

The endpoint is intended for machine-to-machine calls from an external scheduler. It is not a normal application-user API.

## Authentication

Send the shared secret in:

```text
X-Cron-Secret: <secret>
```

The server reads the expected value from:

```env
WHATSAPP_CRON_SECRET=<long-random-secret>
```

Never put the secret in a URL, commit it to source control, or log it. Use a different secret from
`NOTIFICATION_CRON_SECRET`.

## Example cron-job.org configuration

```text
Method: POST
URL: https://<backend-domain>/api/internal/whatsapp/sync/
Header:
    X-Cron-Secret: <secret>
```

Use HTTPS in production. **Run it every 10 to 15 minutes.** Each company's sync holds a 10 minute lease, so a run that
overlaps a still-running one for the same company skips that company instead of syncing it twice.

## What each run does

For every ACTIVE company the run syncs only connections that are enabled, not paused, have a key and a provider URL,
**and whose first import was already confirmed**. Companies that have not confirmed their first import are never
synced by the cron; their preview and first import are started by the company superadmin from the app.

Per company: ask the provider to refresh, read its pages (at most 50), store new chats as `PENDING` (or `CLIENT` when
the number already belongs to a contact or account), and only refresh the last message of chats already stored.
Every run writes a sync log (`GET /api/whatsapp/sync-logs/`).

## Response

HTTP 200 when every company that ran finished without a failure:

```json
{
  "status": "processed",
  "companies_synced": 3,
  "chats_created": 12,
  "chats_updated": 5,
  "failures": 0
}
```

If any company fails (provider unreachable, key rejected, unexpected error), the other companies are still synced and
the endpoint answers HTTP 500 so the scheduler can alert:

```json
{"detail": "WhatsApp sync failed.", "failed_companies": 1}
```

Missing or wrong secret: HTTP 401 `{"detail": "Invalid cron credentials."}`. With `WHATSAPP_CRON_SECRET` unset, every
request is refused.

## Architecture

```text
External Scheduler
       |
       | HTTPS POST + X-Cron-Secret
       v
WhatsappCronSyncView
       |
       v
SyncAllConnectionsUseCase  -- one try/except per company
       |
       v
SyncConnectionUseCase (lease) -> provider client -> IngestWhatsappChatsUseCase
       |
       v
Repositories (company-scoped) / PostgreSQL
```

## Security notes

- The cron secret is mandatory; missing or incorrect secrets return HTTP 401.
- JWT authentication alone does not grant access; GET does not trigger a sync.
- The secret is compared using `hmac.compare_digest`.
- Neither the provider API key (plain or encrypted), the secret nor provider response bodies are logged or returned.
- Internal exception details are not returned to the caller.
