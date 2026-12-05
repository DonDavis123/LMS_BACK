# Tasks API

Why: a completed task is not finished work until an admin has checked it. Tasks
therefore have an **Open** table and a **Completed** table, and an admin
**verifies** (closes) a task once the work is confirmed. A verified task is locked
until an admin reopens it.

All endpoints are tenant scoped: a company only ever sees and changes its own
tasks. A task of another company behaves exactly like a task that does not
exist. A Relationship Manager only sees the tasks that belong to them or to
their leads / contacts.

Auth: JWT, company user (`IsAuthenticated` + `IsCompanyUser`). Unauthenticated
requests get `401`.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/tasks/` | Paginated, searchable, filterable list. Verified tasks are hidden unless asked for. |
| `POST` | `/api/tasks/` | Create a task. |
| `GET` | `/api/tasks/<task_id>/` | Task detail (verified tasks can be read). |
| `PATCH` | `/api/tasks/<task_id>/` | Edit a task. `400` when the task is verified. |
| `DELETE` | `/api/tasks/<task_id>/` | Soft delete. A verified task can only be deleted by an admin. |
| `POST` | `/api/tasks/<task_id>/verify/` | Verify (close) a completed task. **Admin only.** |
| `POST` | `/api/tasks/<task_id>/reopen/` | Reopen a verified task. **Admin only.** |
| `POST` | `/api/tasks/bulk-verify/` | Verify up to 100 tasks, with a result per task. **Admin only.** |

## Lifecycle

`status` is unchanged (`Not Started`, `Deferred`, `In Progress`, `Waiting for Input`,
`Completed`). There is **no new status**: a verified task is still `Completed`,
so everything that treats "not Completed" as open (contact next task, daily
briefing, dashboard, lead attention, calendar) keeps working.

| State | Rule | `verification_status` |
|---|---|---|
| **Open** | `status` is anything except `Completed` | `Not Completed` |
| **Completed, awaiting verification** | `status == Completed` and `verified_at` is null | `Pending` |
| **Verified (closed)** | `status == Completed` and `verified_at` is set | `Verified` |

- Moving a task **to** `Completed` sets `completed_at` / `completed_by_id`
  (the user who made the change). Moving it **away** from `Completed` clears them.
- A completed task that is **not verified** can go back to any open status with
  the normal `PATCH` on `status`, by anyone who can edit it.
- A **verified** task is locked: every `PATCH` (status included) fails with `400`
  `Verified tasks cannot be edited. Reopen the task first.` Only the reopen
  endpoint unlocks it, and it clears the verification.
- Verification only exists while the task is `Completed`: if the status ever
  leaves `Completed`, `verified_at`, `verified_by_id` and `verification_note`
  are cleared.
- Tasks that were already `Completed` when this feature was deployed were
  migrated as **verified** (`verified_at = completed_at = updated_at`,
  `verified_by = null`), so the awaiting-verification queue starts empty.

## Permissions

| Action | ADMIN / SUPERADMIN | SALES_MANAGER | SALES_EXECUTIVE | RELATIONSHIP_MANAGER |
|---|---|---|---|---|
| Verify / bulk verify | yes (also their own completed tasks) | `403` | `403` | `403` |
| Reopen a verified task | yes | `403` | `403` | `403` |
| Edit a verified task | no (reopen first) | no | no | no |
| Delete a verified task | yes | `400` | `400` | `400` |
| Move an unverified completed task back to an open status | yes | yes | yes | yes (own scope) |

The role is checked in the view (`403`) and again in the use case.

## `GET /api/tasks/`

Query parameters: `page` (default `1`), `page_size` (default `20`, max `50`),
`sort_by`, `sort_direction` (`asc` / `desc`), `search` and `filters` (a JSON
array of `{field, operator, value}`; URL-encode it).

`search` (max 100 characters) is a case-insensitive partial match on the
subject and on the names of the related lead, contact, company, owner and
assignee. It combines (AND) with `filters`, sorting and pagination, and it never
reveals verified tasks: they only appear when the `verification` filter selects
`Verified`.

### Open and Completed tables

```
# Open table
GET /api/tasks/?filters=[{"field":"status","operator":"not_equals","value":"Completed"}]

# Completed table, awaiting verification
GET /api/tasks/?filters=[{"field":"verification","operator":"equals","value":"Pending"}]

# Completed table, verified (closed)
GET /api/tasks/?filters=[{"field":"verification","operator":"equals","value":"Verified"}]

# Everything completed, verified or not
GET /api/tasks/?filters=[{"field":"verification","operator":"in","value":["Pending","Verified"]}]
```

### Default hiding

Like closed leads, **verified tasks are left out of the list unless a
`verification` filter positively selects `Verified`** (`equals "Verified"` or `in`
containing `"Verified"`). `not_equals` / `not_in` never bring them back. The
pagination `total` follows the same rule. The same default applies to
everything built on the task list, for example the tasks export.

### Filter fields

| Field | Operators | Value |
|---|---|---|
| `subject`, `contact_name` | `contains`, `not_contains`, `equals`, `not_equals`, `starts_with`, `ends_with` | text |
| `related_to` (lead, contact or company name) | same as above | text |
| `priority`, `status` | `equals`, `not_equals`, `in`, `not_in` | enum value (list for `in` / `not_in`) |
| **`verification`** | `equals`, `not_equals`, `in`, `not_in` | `Pending` or `Verified` (list for `in` / `not_in`) |
| `due_date` | `equals`, `before`, `after`, `between` | ISO date (`{"from","to"}` for `between`) |
| `created_at`, `updated_at`, **`completed_at`** | `equals`, `before`, `after`, `between` | ISO date or datetime |
| `created_by`, `owner`, `assigned_to`, `responsible`, **`completed_by`**, **`verified_by`** | `equals`, `not_equals`, `in`, `not_in` | UUID (list for `in` / `not_in`) |

`verification` values: `Pending` = `status == Completed` and not verified;
`Verified` = verified. Any other value is a `400`.

### Sort fields

`subject`, `due_date`, `priority`, `status`, `related_to`, `owner`, `assigned_to`,
`created_at`, **`completed_at`**, **`verified_at`**, **`completed_by`** (name),
**`verified_by`** (name). Text columns sort case-insensitively.

### Response row

Additive fields are in bold; the rest is unchanged.

```json
{
  "results": [
    {
      "id": "7621ad2b-48f0-4a41-b319-fae6ad2f6cf7",
      "subject": "Send revised quote",
      "due_date": "2026-12-10",
      "priority": "High",
      "owner_id": "2f9b6a64-5a3e-4d27-b0a1-9c6f7e2d1a55",
      "owner_name": "Asha Verma",
      "assigned_to_id": null,
      "assigned_to_name": null,
      "reminder_at": null,
      "lead_id": "6d1f0c3e-0f4c-4a52-9a67-3c2f3b0c9a11",
      "lead_name": "Priya Nair",
      "contact_id": null,
      "contact_name": null,
      "account_id": null,
      "account_name": null,
      "status": "Completed",
      "description": null,
      "created_by_id": "2f9b6a64-5a3e-4d27-b0a1-9c6f7e2d1a55",
      "created_at": "2026-12-01T09:00:00+05:30",
      "updated_at": "2026-12-05T16:20:00+05:30",
      "completed_at": "2026-12-05T16:20:00+05:30",
      "completed_by_id": "2f9b6a64-5a3e-4d27-b0a1-9c6f7e2d1a55",
      "completed_by_name": "Asha Verma",
      "verified_at": null,
      "verified_by_id": null,
      "verified_by_name": null,
      "verification_note": null,
      "verification_status": "Pending"
    }
  ],
  "pagination": { "page": 1, "page_size": 20, "total": 1, "total_pages": 1 }
}
```

The write responses (`POST`, `PATCH`, verify, reopen) return the same fields
except the `*_name` ones.

The completion and verification fields are read-only: `POST` and `PATCH` ignore
them if sent.

## `POST /api/tasks/<task_id>/verify/`

Admin only. The task must be `Completed`, not deleted and not yet verified.
Admins may verify tasks they completed themselves.

Request (the body may be empty):

```json
{ "note": "Quote confirmed with the client." }
```

| Field | Type | Rules |
|---|---|---|
| `note` | string, optional | Blank allowed, max 1000 characters. |

Response `200`: the task (`verification_status: "Verified"`, `verified_at`,
`verified_by_id`, `verification_note` set). A `TASK_VERIFIED` event is recorded on
the task and on its lead / contact / company: `Task <subject> was verified and closed.`

Errors:

| Status | `detail` |
|---|---|
| `403` | `Only an admin can verify tasks.` |
| `400` | `Task not found.` (unknown, deleted or another company's task) |
| `400` | `Only a completed task can be verified.` |
| `400` | `Task is already verified.` |
| `400` | field errors, e.g. a note over 1000 characters |

## `POST /api/tasks/<task_id>/reopen/`

Admin only. The task must be verified. Clears the verification and the
completion, and sets the new status.

Request (the body may be empty):

```json
{ "status": "In Progress" }
```

| Field | Type | Rules |
|---|---|---|
| `status` | choice, optional | Any status **except** `Completed`. Default `In Progress`. |

Response `200`: the task, now open (`verification_status: "Not Completed"`). It shows
in the default list again. A `TASK_REOPENED` event is recorded.

Errors: `403` `Only an admin can reopen a verified task.`; `400`
`Only a verified task can be reopened.`; `400` `Task not found.`; `400` for a
`status` of `Completed` or an unknown value.

## `POST /api/tasks/bulk-verify/`

Admin only. Every task is verified in its own transaction, so one failing task
never stops the others. Ids are de-duplicated and handled in the order given.

```json
{
  "task_ids": [
    "7621ad2b-48f0-4a41-b319-fae6ad2f6cf7",
    "0b9a3f52-7a52-4f0e-8ad3-5e4c1c1c7d02"
  ],
  "note": "Weekly review"
}
```

| Field | Type | Rules |
|---|---|---|
| `task_ids` | list of UUID, **required** | 1–100 ids. |
| `note` | string, optional | Blank allowed, max 1000 characters. Applied to every verified task. |

Response `200`:

```json
{
  "verified": ["7621ad2b-48f0-4a41-b319-fae6ad2f6cf7"],
  "skipped": [
    { "id": "0b9a3f52-7a52-4f0e-8ad3-5e4c1c1c7d02", "reason": "Task is already verified." }
  ]
}
```

Skip reasons are the same as for a single verify: `Task not found.`,
`Only a completed task can be verified.`, `Task is already verified.`.

Errors: `403` for a non-admin (nothing is verified); `400` for an empty list, more
than 100 ids or an invalid id.

## Timeline

| `event_type` | When | Targets |
|---|---|---|
| `TASK_COMPLETED` | a task moves to `Completed` (existing) | task, lead / contact / company |
| `TASK_VERIFIED` | verify, bulk verify | task, lead / contact / company |
| `TASK_REOPENED` | reopen | task, lead / contact / company |

## Notes

- **Deploy:** run `python manage.py migrate` (`tasks/0007_task_completion_verification`). It adds the five columns, two indexes and marks every existing `Completed` task as verified.
- Counts are cached per company and filter (see [redis-cache.md](redis-cache.md)); every verify / reopen is a normal save and refreshes them. With a persistent Redis, flush the cache once after the migration, because its backfill uses `QuerySet.update()`, which sends no signal.
- `PATCH` on a verified task returns `400`, not `403`: the user may be allowed to edit tasks in general, it is this task that is closed.
