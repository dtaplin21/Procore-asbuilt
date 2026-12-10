# Offline field sync — schema & contract

Implements the locked decisions in
[`Notes/architectural-impact/offline-field-sync-decisions.md`](../architectural-impact/offline-field-sync-decisions.md).

## Tables (High: `registered_devices`)

### `registered_devices`

| Column | Type | Notes |
|--------|------|-------|
| `id` | PK | Server device id |
| `device_key` | string, unique | Stable client-generated id |
| `user_id` | FK users, nullable | Last bound account |
| `platform` | string | ios / android / web |
| `app_version` | string, nullable | |
| `registered_at` | timestamptz | |
| `last_seen_at` | timestamptz | |

### `inspection_markup_events` (append-only)

| Column | Type | Notes |
|--------|------|-------|
| `id` | PK | Server event id |
| `client_event_id` | UUID string, unique | Idempotent sync |
| `device_id` | FK registered_devices | **Required** |
| `user_id` | FK users | |
| `project_id` | FK projects | |
| `drawing_id` | FK drawings | |
| `drawing_revision_token` | string | Snapshot at download |
| `page` | int | |
| `event_kind` | string | `create` \| `amend` \| `void` |
| `markup_entity_id` | string | Client logical markup id (stable across amend/void) |
| `supersedes_event_id` | string, nullable | Prior `client_event_id` |
| `payload_json` | JSON | Geometry + labels for create/amend; void may be empty |
| `created_at` | timestamptz | Client event time (authoritative for order with tie-break) |
| `received_at` | timestamptz | Server ingest time |
| `apply_status` | string | `applied` \| `stale_revision` \| `rejected` |

No `UPDATE` of event rows. Amends/voids are new rows.

### `sync_conflicts`

| Column | Type | Notes |
|--------|------|-------|
| `id` | PK | |
| `device_id` | FK registered_devices | |
| `user_id` | FK users, nullable | |
| `client_event_id` | string | Offending event |
| `conflict_kind` | string | e.g. `stale_revision`, `unknown_target`, `auth` |
| `detail_json` | JSON | |
| `created_at` | timestamptz | |
| `resolved_at` | timestamptz, nullable | |

## Sync apply rules (server)

1. Upsert `registered_devices` by `device_key`; require `device_id` on every event.
2. Dedupe on `client_event_id`.
3. If `drawing_revision_token` ≠ current server token for `drawing_id` → set `apply_status=stale_revision`, insert `sync_conflicts`, **do not remap**.
4. Else append event and materialize read model if/when needed (projection from events).
5. Auth failure on flush → client keeps queue; server returns 401 without deleting client state.

## Code pointers

| Piece | Path |
|-------|------|
| ORM | `backend/models/offline_sync.py` |
| Migration | `backend/alembic/versions/o1f2f3l4i5n6_add_offline_field_sync_tables.py` |
| Shared TS types | `shared/offline_sync.ts` |
| Online markups (desk, mutable) | `backend/models/drawing_markup.py` |

## Verification

```bash
cd backend
./venv/bin/alembic upgrade head
./venv/bin/python -c "from models.offline_sync import RegisteredDevice, InspectionMarkupEvent, SyncConflict; print('ok')"
```
