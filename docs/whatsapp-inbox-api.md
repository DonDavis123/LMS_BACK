# WhatsApp Inbox API (Part 3)

Company **SUPERADMIN** only. Every endpoint also needs WhatsApp to be enabled for the
company by the platform operator (`403` with *"WhatsApp is not enabled for your company.
Ask your platform administrator."* otherwise). A chat of another company is always
`404 {"detail": "Chat not found."}`.

Base path: `/api/whatsapp/inbox/`. Chats are filled by the sync (Part 2).

## States

```
                  approve (creates a Lead)
              ┌──────────────────────────────► APPROVED
              │
 sync ──► PENDING ── merge (into a Lead) ─────► MERGED
              │  ▲
       reject │  │ restore
              ▼  │
            REJECTED

 CLIENT  (the number belongs to a contact/account; read-only. Set by the sync,
          or by an approve that finds the number is a client now.)
```

Only `PENDING` can be approved, rejected or merged. `REJECTED → PENDING` through restore.
Bulk undo also moves chats back to `PENDING` (see below). Every transition sets
`reviewed_by` and `reviewed_at`. Reject reasons: `JOB_APPLICANT`, `SPAM`,
`NOT_INTERESTED`, `OTHER` (a `note` is required for `OTHER`).

## InboxRow

```json
{
  "id": "6f1c…", "phone": "+916585028139",
  "first_message": "Hi, price?", "first_message_at": "2026-11-01T10:00:00Z",
  "last_message": "Thanks", "last_message_at": "2026-11-01T10:05:00Z",
  "temp_name": "WhatsApp Lead 0007", "number": 7,
  "state": "pending",
  "possible_duplicate": true,
  "matched_record": {"type": "lead", "id": "…", "name": "Asha Rao"},
  "lead": null,
  "reject_reason": "", "reject_note": "",
  "reviewed_by": null, "reviewed_at": null, "batch_id": null
}
```

`possible_duplicate` is true when the number matches a **lead**. `matched_record.type` is
`lead`, `contact` or `account` (contact/account chats are `client`).
`lead` is `{id, name}` once approved/merged.

## Read

### `GET /api/whatsapp/inbox/`
Query: `state` (`pending|approved|rejected|merged|client`), `search` (phone, temp name or
first message), `date_from`, `date_to` (ISO dates, inclusive, on `first_message_at`),
`possible_duplicate=true`, `keyword` (see [Keyword filter](#keyword-filter)), `page`,
`page_size` (default 25, max 100; larger is clamped).
Order: `first_message_at` newest first, then `id`.

```json
{
  "results": [ /* InboxRow */ ],
  "pagination": {"page": 1, "page_size": 25, "total": 130, "total_pages": 6},
  "counts": {"pending": 90, "approved": 20, "rejected": 12, "merged": 3, "client": 5}
}
```

`counts` are the company's totals per state (one grouped query). They follow the date range
and the `keyword` (so the tabs match the list) but not `state`, `search` or
`possible_duplicate`, so the tabs keep their numbers.

### `GET /api/whatsapp/inbox/keywords/`
The keyword chips of the filter, from the faigen service (same permissions as the inbox):
```json
{"results": [{"keyword": "nri", "conversations": 11, "last_matched_at": "2026-12-04T20:11:15.283Z"}]}
```
Unconfigured options, blank and duplicate keywords are left out. Cached 5 minutes per company.

| Status | When |
|---|---|
| `200 {"results": []}` | `FAIGEN_COMPANY_ID` is set and this is another company (the service is not called) |
| `503` `"The keyword filter is not configured."` | `FAIGEN_API_KEY` or `FAIGEN_API_BASE_URL` is empty |
| `502` `"The keyword service rejected its API key."` | the faigen service answered 401 / 403 |
| `502` | any other faigen failure (timeout, HTTP error, unexpected answer) |

### `GET /api/whatsapp/inbox/summary/`
`{"pending": 90, "approved": 20, "rejected": 12, "merged": 3, "client": 5}`

### `GET /api/whatsapp/inbox/<chat_id>/` → InboxRow

## Keyword filter

`?keyword=nri` (max 100 characters) narrows the inbox to the chats whose conversation carries
that keyword. The server asks the company's own leads provider
(`GET {provider_base_url}/api/external/whatsapp-leads/?keyword=nri&page=N`, with the company's
stored key, every page) for the conversation ids, then filters the stored chats by them. The
same `keyword` goes in the bulk `filters` object; it only matters with `select_all_matching`.

* The ids are cached 45 seconds per company and keyword, so the list, bulk preview and bulk
  execute see the same chats and `COUNT_CHANGED` is not triggered by the provider's data
  changing in between. A failure is never cached.
* A lookup that cannot be completed is an error, never a partial or an unfiltered list (a bulk
  "select all matching" would otherwise miss or hit the wrong chats): `502` with a fixed message
  (also when the provider has more than 100 pages for the keyword), `400`
  `"WhatsApp is not set up for your company yet."` without a stored key, `503` without
  `WHATSAPP_ENCRYPTION_KEY`, `409` when the stored key cannot be decrypted.
* With `FAIGEN_COMPANY_ID` set, another company's `keyword` is refused:
  `400 {"detail": "The keyword filter is not available for your company."}` on the inbox list
  and on bulk preview / execute.

### Environment variables

| Variable | Default | |
|---|---|---|
| `FAIGEN_API_KEY` | empty | Global key of the faigen service (header `x-api-key`). Empty: `/inbox/keywords/` answers 503. Not a company's provider key. |
| `FAIGEN_API_BASE_URL` | `https://myagent.faigen.in` | Base URL of the faigen service. |
| `FAIGEN_COMPANY_ID` | empty | UUID of the ONE company that owns the faigen account. Set: only that company gets options and may use `keyword`. Empty: every company may use the key, which is only safe while the LMS has a single company. |
| `KEYWORD_IDS_CACHE_SECONDS` | `45` | How long a keyword's conversation ids are cached. `0` turns it off. |
| `KEYWORD_CATALOG_CACHE_SECONDS` | `300` | How long a company's keyword options are cached. `0` turns it off. |

Never put a key in code, tests or logs.

## Single actions

### `POST …/<chat_id>/approve/`
Body (all optional): `{"name": "Asha Rao", "owner_id": "…", "lead_status": "New", "lead_source": "WhatsApp"}`

```json
{"chat": { /* InboxRow, state "approved" */ }, "lead": {"id": "…", "name": "Asha Rao"}}
```

- Lead: `name` = given name, else the chat's `temp_name` (then `name_pending=true`);
  `phone` = the chat number; `description` = first message; source/status from the body,
  else the connection's settings; `whatsapp_conversation_id` and `first_contacted_at`
  from the chat. The timeline actor is the reviewing superadmin; event
  `LEAD_CREATED_FROM_WHATSAPP`.
- Owner: `owner_id` if given (must be an active ADMIN/SUPERADMIN of the company), else the
  connection's single owner, else the next rotation owner. The rotation pointer moves only
  when a rotation owner was used and the lead was created. No owner → `400`.
- `409` when the number already exists:

```json
{"detail": "…", "code": "LEAD_EXISTS",
 "matched_record": {"type": "lead", "id": "…", "name": "Asha Rao"}}
```
  `LEAD_EXISTS`: nothing changes (merge instead). `CLIENT_EXISTS` (a contact/account):
  the chat is marked `client` and that change is kept.
- Owner notifications are not built (see CHANGES.md).

### `POST …/<chat_id>/reject/`
`{"reason": "SPAM", "note": "optional"}` → `{"chat": InboxRow}`

### `POST …/<chat_id>/merge/`
`{"lead_id": "…"}` → `{"chat": InboxRow}`. The lead must be of this company, not deleted
and not converted. Only the description changes:
`<old>\n\n--- 01 Dec 2026 ---\n<first message>`. Status, owner and everything else stay.
Timeline event `LEAD_WHATSAPP_MERGED`.

### `POST …/<chat_id>/restore/`
`REJECTED → PENDING`; clears reason, note and batch → `{"chat": InboxRow}`

## Bulk

Selection body `S` (the server resolves the chats from stored rows, never from what the
browser loaded):

```json
{"action": "approve", "ids": ["…", "…"]}
```
```json
{"action": "reject", "select_all_matching": true,
 "filters": {"search": "price", "date_from": "2026-11-01", "date_to": "2026-11-30",
             "possible_duplicate": false, "keyword": "nri"},
 "excluded_ids": ["…"]}
```
`select_all_matching` **always** means `PENDING` chats. Send `ids` or
`select_all_matching`, not both (max 5000 ids).

### `POST /api/whatsapp/inbox/bulk/preview/` — body `S`
```json
{"total_matched": 120, "actionable": 112, "will_create": 112,
 "possible_duplicates_skipped": 6, "skipped_clients": 1, "skipped_not_pending": 1,
 "over_cap": false, "cap": 500}
```
Approve: actionable = pending chats without a lead match (possible duplicates are skipped,
never auto-merged). Reject: all pending chats. Client chats are always skipped.

### `POST /api/whatsapp/inbox/bulk/execute/` — body `S` plus
- approve: `owner_id` **or** `use_default_assignment: true`; optional `lead_status`, `lead_source`
- reject: `reason`, optional `note`
- `confirm_count`: the `actionable` number the user saw

`confirm_count` ≠ the current `actionable` → `409 {"detail", "code": "COUNT_CHANGED", "actionable": N}`.
`actionable` > `WHATSAPP_BULK_MAX_ACTION` (default 500) → `400 "Too many chats. Narrow the filter."`.
Chats are processed one at a time (chunks of 50, oldest first), each in its own transaction,
so one failure never blocks the rest. It is synchronous (no Celery).

```json
{"batch_id": "…", "created": 110, "rejected": 0,
 "possible_duplicates_skipped": 7, "clients_skipped": 2, "failed": 1,
 "failures": [{"chat_id": "…", "reason": "Selected owner is inactive."}]}
```
`possible_duplicates_skipped` / `clients_skipped` include the ones skipped before starting
and the ones found while running.

### `POST /api/whatsapp/inbox/bulk/<batch_id>/undo/`
Unknown or other company's batch → `404`; already undone → `409`.

- Reject batch: its chats go back to `PENDING`.
- Approve batch: a lead is **untouched** when it is not converted, not deleted and
  `updated_at - created_at <= 5 s`. Untouched leads are soft-deleted and their chats go
  back to `PENDING`; the others stay as they are.

```json
{"undone": 9, "not_undone": [{"lead_id": "…", "chat_id": "…", "reason": "The lead was edited after approval."}]}
```
