# Offline field sync — locked decisions

Decisions for mobile / limited-connectivity inspection markups and sync.
These override any earlier “table listed, strategy TBD” notes.

## 1. Markup conflict resolution → append-only events

**Decision:** Offline `inspection_markups` are **append-only events**, not mutable rows and not last-write-wins. No merge UI in v1.

| Rule | Detail |
|------|--------|
| Event kinds | `create`, `amend`, `void` (void = soft-delete as an event) |
| Identity | `client_event_id` (UUID from device) is the idempotency key |
| Ordering | Apply by `(device_id, created_at, client_event_id)`; optional `supersedes_event_id` for amends/voids |
| `sync_conflicts` | Only for **non-applicable** events (unknown target, revision mismatch, auth/device issues)—not “two edits of one row” |
| Desk CRUD | Existing online `drawing_markups` PATCH may remain for connected desk UX; **offline sync must not ship mutable in-place updates** |

**Why:** Matches audit-trail philosophy; two inspectors offline cannot silently clobber each other on reconnect.

## 2. Mid-inspection drawing revisions → reject / flag, never silent remap

**Decision:** Markups bind to a **drawing revision snapshot** taken at download.

| Field (conceptual) | Role |
|--------------------|------|
| `drawing_id` | Sheet identity |
| `drawing_revision_token` | Stable stamp at download (`indexed_at` ISO, content hash, or explicit revision id) |

On sync:

- Same revision → accept events.
- Server drawing revised / superseded → **do not remap geometry**. Persist the payload and open a `sync_conflicts` row (or event status `stale_revision`). Human re-base or re-inspect on the new sheet.

Same class of risk as stale overlay geometry after re-index (`built_from_indexed_at`); silent remapping is out of scope.

## 3. Offline session / token expiry → queue outlives access token

**Decision:** Multi-day field work must not lose the offline queue to access-token expiry.

| Rule | Detail |
|------|--------|
| Queue | Persisted on device independently of access-token lifetime |
| Auth | Mobile client uses refresh-capable auth; refresh **before** flush on reconnect |
| On 401 / refresh failure | Keep queue; prompt re-auth; **never delete** queued events |
| Product window | Target refresh / offline promise **≥ 14 days** unless IdP policy forces shorter—then shorten the promised offline window, not queue retention |

## 4. `registered_devices` priority → High

**Decision:** Device registry is **High**, not Medium.

Every synced inspection/markup event and related audit row must carry `device_id` → `registered_devices` (platform, app version, `registered_at`, `last_seen_at`, `user_id`).

Register on first successful auth/sync. Required for audit-grade provenance when findings are disputed.

## References

- Engineering schema & sync contract: [`Notes/technical-implementation/offline-field-sync.md`](../technical-implementation/offline-field-sync.md)
- Current online markups (mutable): `backend/models/drawing_markup.py`
- Overlay index staleness parallel: `backend/services/overlay_index_binding.py`
