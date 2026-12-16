# Error Handling — Engineering Design Doc

| | |
|---|---|
| **Status** | Accepted / implemented |
| **Audience** | Backend, web, iOS (Capacitor), support |
| **Owners** | Platform / API + client |
| **Last updated** | 2026-12-15 |
| **Related PRs** | [#4](https://github.com/dtaplin21/Procore-asbuilt/pull/4) (side effects), [#5](https://github.com/dtaplin21/Procore-asbuilt/pull/5) (UI/offline), [#6](https://github.com/dtaplin21/Procore-asbuilt/pull/6) (enforcement) |

This document is the **canonical** description of how failures are represented, logged, surfaced to users, and enforced in CI. It follows the usual large-company design-doc shape (context → goals → design → catalog → playbooks → alternatives), inspired by [Google design docs](https://www.industrialempathy.com/posts/design-docs-at-google/), [Stripe’s HTTP error categories](https://docs.stripe.com/error-low-level), and stable machine-readable API error catalogs (RFC 9457 Problem Details pattern).

For architecture tradeoffs, see [`../architectural-impact/error-handling-decisions.md`](../architectural-impact/error-handling-decisions.md). Older logging notes live in [`../ERROR_LOGGING_STRATEGY.md`](../ERROR_LOGGING_STRATEGY.md) and defer here for the API contract.

---

## 1. Context and scope

### Problem we solved

Before this work, clients saw inconsistent failure shapes (raw FastAPI `detail` strings, generic `"Request failed with status N"`, and occasional unstructured 500s). Field users on iPad often lose connectivity; AI paths sometimes failed silently into fallbacks; background jobs and Procore sync side effects could fail without a queryable code.

### In scope

- Single JSON **error envelope** for all HTTP API failures
- Shared **error code registry** (Python ↔ TypeScript)
- Backend exception **boundary** (handlers), typed `AppError`s, jobs, AI degradation, side effects
- Client **one parsing path** (`toApiError` / `requestJson`), retries, auth, UI surfaces, offline reconnect
- **Enforcement**: contract tests + CI static checks

### Out of scope

- Changing Procore’s own error formats (we translate at our boundary)
- Full RFC 9457 `application/problem+json` content-type migration (envelope is Problem Details–inspired, not wire-identical)
- Formal SLO / error-budget policy (can be added later; correlation IDs are in place)

---

## 2. Goals and non-goals

### Goals

1. **One envelope everywhere** — every API error body uses the same schema; clients never invent parsers per route.
2. **Branch on `code`, not on message text** — stable machine-readable codes; human `message` may change.
3. **Safe 5xx copy** — clients never receive stack traces, SQL, or secrets in `message`.
4. **Correlate support** — every error carries `request_id` matching `X-Request-Id`.
5. **Degrade loudly for AI** — fallbacks return 200 with `meta.degraded` / `AI_DEGRADED`, not silent wrong answers.
6. **No silent side effects** — enqueue/sync failures are logged (and often persisted), never `except: pass`.
7. **Field-ready offline** — `NETWORK_OFFLINE` messaging + reconnect refetch on Capacitor/web.

### Non-goals

- Perfect localization of every message in v1
- Per-endpoint OpenAPI error catalogs (registry + contract tests are the contract for now)
- Automatic user-facing toast for every query failure (screens use `ErrorState`; mutations use toasts)

---

## 3. Design overview

```text
  Client (web / iPad Capacitor)
       │  requestJson / apiFetch
       │  ← ApiError { status, code, message, details?, requestId? }
       ▼
  ┌─────────────────────────────────────────────────────────┐
  │  FastAPI app                                            │
  │  RequestResponseLoggingMiddleware  → X-Request-Id       │
  │  Routes / services raise AppError (or typed subclasses) │
  │  register_error_handlers(app)  → single envelope        │
  │  AI: with_ai_fallback → meta.degraded + X-Degraded      │
  │  Jobs: job_failure_fields → error_code / error_details  │
  └─────────────────────────────────────────────────────────┘
```

**Principle:** let exceptions bubble to a **boundary**. Handlers format + log. Routes should raise typed errors, not catch-and-return ad hoc JSON.

---

## 4. Error envelope (API contract)

Every failed HTTP response body:

```json
{
  "error": {
    "code": "PROJECT_NOT_FOUND",
    "message": "Project not found.",
    "request_id": "58174611-c464-47f5-925e-309f0fdfcbb8",
    "details": { }
  }
}
```

| Field | Required | Who uses it | Notes |
|-------|----------|-------------|--------|
| `error.code` | yes | Client branching, logs, job columns | Stable `SCREAMING_SNAKE` string from the registry |
| `error.message` | yes | UI (`getErrorMessage`) | Safe for users; 5xx is generic (`Something went wrong.`) |
| `error.request_id` | yes | Support / log search | Equals response header `X-Request-Id` |
| `error.details` | no | Forms, upstream status, placement context | Never put secrets here |

**Success with AI degradation** (not an error status):

```json
{
  "notes": "...",
  "meta": {
    "degraded": true,
    "warnings": [
      {
        "code": "AI_DEGRADED",
        "feature": "discrepancy_notes",
        "message": "AI notes unavailable; showing rule-based results.",
        "model": "gpt-4o-mini",
        "error_type": "APIConnectionError"
      }
    ]
  }
}
```

Also sets response header `X-Degraded: AI_DEGRADED`. CORS exposes `X-Request-Id`, `X-Degraded`, `Retry-After`.

### HTTP status vs `code`

Status is the transport signal (Stripe-style categories: content / network / server). `code` is the product signal. Clients should prefer `code` for UX branching and use status for retryability (`ApiError.isRetryable`: 0, 429, 502, 503, 504).

---

## 5. Error code registry

**Source of truth:** [`backend/errors.py`](../../backend/errors.py) (`ERROR_CODES`, `ERROR_REGISTRY`).

**Client mirror:** [`client/src/lib/errorCodes.ts`](../../client/src/lib/errorCodes.ts).

Parity is enforced by:

- `backend/tests/test_error_code_registry.py`
- `client/src/tests/unit/error_codes.test.ts`

### Adding a code (checklist)

1. Add to `ERROR_REGISTRY` / `ERROR_CODES` in `backend/errors.py` with `status` + `source` (`server` or `client`).
2. Mirror in `errorCodes.ts`.
3. Prefer a typed `AppError` subclass if routes will raise it often.
4. Run registry tests.
5. Document retryability / user remedy in the catalog section below if non-obvious.

### Catalog (high-signal codes)

| Code | Typical HTTP | Retry? | When / remedy |
|------|--------------|--------|----------------|
| `VALIDATION_ERROR` | 422 | no | Fix fields in `details.fields` |
| `UNAUTHENTICATED` | 401 | no | Sign in / refresh session |
| `FORBIDDEN` | 403 | no | Wrong role / company |
| `PROJECT_NOT_FOUND` / `DRAWING_NOT_FOUND` / `INSPECTION_RUN_NOT_FOUND` | 404 | no | Navigate away or reload list |
| `PROCORE_AUTH_EXPIRED` | 401 | no | Reconnect Procore (banner CTA) |
| `PROCORE_NOT_CONNECTED` | 404 | no | Connect Procore |
| `PROCORE_RATE_LIMITED` | 429 | yes | Honor `Retry-After` |
| `UPSTREAM_UNREACHABLE` / `UPSTREAM_ERROR` | 502 | yes | Transient Procore/network; retry |
| `AI_UNAVAILABLE` | 503 | yes | Required AI path failed; retry later |
| `AI_DEGRADED` | *(header/meta only)* | n/a | Fallback used; show banner, trust results less |
| `DB_ERROR` / `INTERNAL_ERROR` | 500 | cautious | Generic message; use `request_id` |
| `JOB_FAILED` / `JOB_TIMEOUT` | *(job row)* | depends | Query `job_queue.error_code` |
| Placement codes (`INSPECTION_NO_*`, …) | 422 / job | no | Placement strict-mode failure; inspect details |
| `NETWORK_OFFLINE` | 0 (client) | yes | Wait for reconnect or Retry |
| `NETWORK_ERROR` / `TIMEOUT` | 0 (client) | yes | Check connection; retry |
| `INVALID_RESPONSE` | *status* | no | Non-JSON / empty error body |

Client-only codes are **never** emitted by the server.

---

## 6. Backend design

### 6.1 Boundary — [`backend/api/error_handlers.py`](../../backend/api/error_handlers.py)

Registered from app startup. Handlers:

| Exception | Status | Code | Client message |
|-----------|--------|------|----------------|
| `AppError` | `exc.status_code` | `exc.code` | Real message if &lt;500; else `default_message` |
| `StarletteHTTPException` | as raised | mapped / `HTTP_ERROR` / `INTERNAL_ERROR` | Detail if &lt;500; generic if ≥500 |
| `RequestValidationError` | 422 | `VALIDATION_ERROR` | `Some fields are invalid.` + `details.fields` |
| `httpx.RequestError` | 502 | `UPSTREAM_UNREACHABLE` | Generic upstream unreachable |
| `httpx.HTTPStatusError` | 502 | `UPSTREAM_ERROR` | Generic + `upstream_status` |
| `SQLAlchemyError` | 500 | `DB_ERROR` | `Something went wrong.` |
| `Exception` | 500 | `INTERNAL_ERROR` | `Something went wrong.` |

`error_response()` always sets body `request_id` and header `X-Request-Id`.

**Do not** `raise HTTPException` in `backend/api` or `backend/services` — raise `AppError` subclasses. CI fails if you do (`scripts/check_error_handling.sh`).

### 6.2 Typed errors — [`backend/errors.py`](../../backend/errors.py)

Raise domain subclasses (`ProjectNotFound`, `ProcoreAuthExpired`, `InspectionPlacementError`, …). Keep internal diagnostics in logs / `details`, not in 5xx `message`.

### 6.3 Jobs

Worker maps failures via `job_failure_fields()`:

- `AppError` / placement errors → their `code` + safe message
- `TimeoutError` → `JOB_TIMEOUT`
- anything else → `JOB_FAILED` (raw exception type in details, not in message)

Persisted on `job_queue` (`error_code`, `error_details`, …). Inspection-match failures also finalize the run so UI is not stuck “processing”.

### 6.4 AI / RAG degradation — [`backend/observability/degraded.py`](../../backend/observability/degraded.py)

| Helper | Behavior |
|--------|----------|
| `with_ai_fallback` / `_sync` | Catch AI failures → fallback + `mark_degraded` → still 200 |
| `with_ai_required` / `_sync` | Catch AI failures → raise `AIUnavailable` (503) |

Middleware injects `meta.degraded` into JSON object responses and sets `X-Degraded`.

### 6.5 Side effects — [`backend/observability/side_effects.py`](../../backend/observability/side_effects.py)

Use `run_side_effect(name, fn, **context)` for non-blocking work (e.g. Procore sync enqueue). Failures log `side_effect_failed` with traceback and return `None`. Procore connection sync may persist `sync_status=enqueue_failed` for UI.

**Banned:** `except Exception: pass` anywhere in `backend/` (CI grep).

---

## 7. Client design

### 7.1 One parsing path

| Module | Role |
|--------|------|
| [`client/src/lib/api/http.ts`](../../client/src/lib/api/http.ts) | `apiFetch`, `toApiError`, `requestJson` |
| [`client/src/lib/errors.ts`](../../client/src/lib/errors.ts) | `ApiError`, `getErrorMessage`, `getErrorRequestId` |
| [`client/src/lib/queryClient.ts`](../../client/src/lib/queryClient.ts) | Retries for retryable errors; global auth on 401 |

`toApiError` accepts:

1. Standard envelope
2. Legacy `{ detail: string }`
3. Legacy `{ detail: validation[] }` → `VALIDATION_ERROR`
4. Non-JSON / empty → `INVALID_RESPONSE`

Delete local `response.json().detail` parsers — they recreate the old bug.

### 7.2 User-visible surfaces

| Surface | Use when |
|---------|----------|
| `ErrorBoundary` | Shell + route crash → avoid white screen; offer reload |
| `ErrorState` | Screen-level query failure; show message, optional `request_id`, Retry, Procore CTAs |
| Mutation toasts | Write failures |
| `AiDegradedBanner` | `meta.degraded` / `X-Degraded` via `AI_DEGRADED_EVENT` |
| `ProcoreReconnectBanner` | Auth expired / not connected |
| Form field mapping | `validation_errors.ts` maps `details.fields` onto inputs |

Always render copy through **`getErrorMessage`**, never `error instanceof Error ? error.message`.

### 7.3 Offline / Capacitor

- Offline → `NETWORK_OFFLINE` before or from failed `fetch`
- [`network_reconnect.ts`](../../client/src/lib/network_reconnect.ts) listens to `@capacitor/network` (device) or `window` `online` (browser)
- On reconnect: invalidate failed / retryable queries (`refetchType: "all"`)

There is **no separate native error layer**; the web client rules apply inside the Capacitor shell.

---

## 8. Enforcement and tests

| Check | Location |
|-------|----------|
| Envelope contract (all handler types, `request_id` header match, generic 5xx) | `backend/tests/test_error_contract.py` |
| Registry parity | `test_error_code_registry.py` + `error_codes.test.ts` |
| Jobs | `test_job_worker_errors.py` |
| AI degraded | `test_ai_degradation.py` |
| Client parsers / offline / messages | `client/src/tests/unit/api_error.test.ts`, … |
| Static CI | `scripts/check_error_handling.sh` via `npm run check:errors` and `.github/workflows/ci.yml` |

Static script fails on:

1. `raise HTTPException` under `backend/api` or `backend/services`
2. `except Exception: pass` under `backend`
3. `instanceof Error ? …message` under `client/src`

---

## 9. Playbooks (what to do)

### New API route failure

```python
from errors import ProjectNotFound, DomainValidationError

if not project:
    raise ProjectNotFound()
```

Do not return `{"detail": ...}` or raise `HTTPException`.

### New client fetch

```ts
import { requestJson } from "@/lib/api/http";
import { getErrorMessage } from "@/lib/errors";

try {
  return await requestJson<T>("/api/...");
} catch (e) {
  toast({ description: getErrorMessage(e) });
}
```

### Support: user reports a failure

1. Ask for **Request ID** shown under ErrorState (or from HAR `X-Request-Id`).
2. Search logs for that `request_id`.
3. Map `code` via this doc’s catalog.

### AI looks “wrong” but status is 200

Check `X-Degraded` / `meta.warnings` — likely intentional fallback (`AI_DEGRADED`).

---

## 10. Alternatives considered

| Option | Why not (for now) |
|--------|-------------------|
| Dual envelopes (legacy `detail` + new) forever | Clients keep special-casing; we keep a temporary legacy parser only |
| RFC 9457 wire format (`type` URI, `application/problem+json`) | Higher migration cost; our `{ error: { code, message, request_id } }` is enough and already shipped |
| Catch-all `try/except` in every route | Hides bugs; duplicates formatting; boundary already handles it |
| Silent AI fallback without meta | Field users cannot tell model vs rule-based output |
| Native iOS error UI layer | Capacitor WebView already hosts the React app; one UX is cheaper |

---

## 11. Rollout map (historical)

| Phase | Outcome |
|-------|---------|
| 1 | Boundary + envelope + CORS expose headers |
| 2 | Client `ApiError` / `requestJson` / queryClient |
| 3 | Route migration off `HTTPException`; grep check on |
| 4 | Job `error_code` columns + structured failures |
| 5 | AI degradation + side-effect helper |
| 6 | ErrorBoundary, ErrorState, banners, offline |

Phases 1–4 landed earlier on `main`; remaining polish shipped as stacked PRs #4–#6.

---

## 12. References

**Internal**

- [`backend/api/error_handlers.py`](../../backend/api/error_handlers.py)
- [`backend/errors.py`](../../backend/errors.py)
- [`backend/observability/degraded.py`](../../backend/observability/degraded.py)
- [`backend/observability/side_effects.py`](../../backend/observability/side_effects.py)
- [`backend/observability/request_logging_middleware.py`](../../backend/observability/request_logging_middleware.py)
- [`client/src/lib/api/http.ts`](../../client/src/lib/api/http.ts)
- [`client/src/lib/errors.ts`](../../client/src/lib/errors.ts)
- [`scripts/check_error_handling.sh`](../../scripts/check_error_handling.sh)
- [`../architectural-impact/error-handling-decisions.md`](../architectural-impact/error-handling-decisions.md)

**External patterns (shape of this doc / contracts)**

- [Design Docs at Google](https://www.industrialempathy.com/posts/design-docs-at-google/) — context, goals/non-goals, design, alternatives
- [Stripe: Advanced error handling](https://docs.stripe.com/error-low-level) — content vs network vs server; retry semantics
- [RFC 9457 Problem Details](https://www.rfc-editor.org/rfc/rfc9457) — stable problem type + human detail + instance id (we map to `code` / `message` / `request_id`)
- [Pragmatic Engineer: RFCs and design docs](https://newsletter.pragmaticengineer.com/p/rfcs-and-design-docs) — service RFC sections (testing, rollout, security)
