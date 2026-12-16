# Error Handling — Architectural Decisions

| | |
|---|---|
| **Status** | Accepted |
| **Companion** | [`../technical-implementation/error-handling.md`](../technical-implementation/error-handling.md) |
| **Last updated** | 2026-12-15 |

Cross-cutting decisions for the shared failure model. Read the technical doc for the full contract and playbooks.

---

## Decision summary

| ID | Decision | Consequence |
|----|----------|-------------|
| D1 | Single JSON envelope `{ error: { code, message, request_id, details? } }` | One client parser; no per-route shapes |
| D2 | Stable string `code` registry mirrored TS ↔ Python | Branch in UI/jobs/logs without parsing prose |
| D3 | Exception boundary formats all HTTP errors | Routes raise; they do not hand-roll JSON errors |
| D4 | 5xx messages are generic; details stay in logs | No accidental secret leakage to clients |
| D5 | AI fallbacks are success + `meta.degraded` | UX can warn without failing the whole request |
| D6 | Side effects log on failure; never empty `except` | Operability over “keep going quietly” |
| D7 | Capacitor uses the web error stack | No parallel native error product |

---

## Tradeoffs

### Envelope vs RFC 9457 Problem Details

We adopted a compact Stripe-like / Problem Details–inspired envelope rather than full RFC 9457 (`type` URI, `title`, `instance`, `application/problem+json`).

- **Pros:** Small migration; matches existing FastAPI JSON clients; `request_id` already used in logs.
- **Cons:** Not standard content-type; future OpenAPI tooling may prefer Problem Details.
- **Revisit when:** External API consumers or partner integrations require RFC 9457.

### Typed `AppError` vs status-only HTTPException

All product failures go through `AppError` (or subclasses). `HTTPException` remains only as a safety net for framework/third-party raises; CI bans new raises in `api/` and `services/`.

- **Pros:** Specific codes (`PROCORE_AUTH_EXPIRED` vs blank 401).
- **Cons:** Authors must know the hierarchy; slightly more imports per route.

### Degraded AI vs hard-fail AI

Feature teams choose `with_ai_fallback` (200 + warning) vs `with_ai_required` (503 `AI_UNAVAILABLE`).

- **Rule of thumb:** User-visible “nice to have” enrichment → fallback. Core correctness that must not invent answers → required.

### Global client retries

`queryClient` retries only retryable `ApiError`s (network / 429 / 502–504). Auth failures are handled once globally (sign-out / reconnect), not retried in a loop.

---

## Dependencies

```text
CORS expose_headers ──► client can read X-Request-Id / X-Degraded
Middleware request_id ──► envelope + logs
ERROR_REGISTRY ──► client errorCodes.ts (parity tests)
Job columns error_code ──► support queries / UI job lists
Capacitor Network plugin ──► reconnect invalidation on iPad
```

---

## Security & privacy

- Never put tokens, passwords, raw SQL, or stack traces in `error.message` or client-visible `details`.
- Upstream URLs in logs strip query strings (`_upstream_url`).
- Support uses `request_id` correlation; do not paste full PII into error `details`.

---

## Testing & enforcement (architecture-level)

Contract + registry + static greps are part of the **merge bar**, not optional cleanup. If a change weakens the envelope or reintroduces silent catches, CI should fail before review.

---

## Follow-ups (non-blocking)

- Optional OpenAPI components for each `code`
- Formal availability SLO / error budget using `request_complete` + error rates
- Gradual removal of legacy `detail` parsing once all callers are on the envelope
