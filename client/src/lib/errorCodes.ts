/**
 * Mirror of backend/errors.py ERROR_REGISTRY.
 * The backend registry is the source of truth. A test fails if these drift.
 */
export const ERROR_CODES = {
  BAD_REQUEST: { status: 400, source: "server" },
  VALIDATION_ERROR: { status: 422, source: "server" },
  UNAUTHENTICATED: { status: 401, source: "server" },
  FORBIDDEN: { status: 403, source: "server" },
  NOT_FOUND: { status: 404, source: "server" },
  CONFLICT: { status: 409, source: "server" },
  PAYLOAD_TOO_LARGE: { status: 413, source: "server" },
  UNSUPPORTED_MEDIA_TYPE: { status: 415, source: "server" },
  RATE_LIMITED: { status: 429, source: "server" },
  INTERNAL_ERROR: { status: 500, source: "server" },
  DB_ERROR: { status: 500, source: "server" },
  SERVICE_UNAVAILABLE: { status: 503, source: "server" },
  PROJECT_NOT_FOUND: { status: 404, source: "server" },
  DRAWING_NOT_FOUND: { status: 404, source: "server" },
  INSPECTION_RUN_NOT_FOUND: { status: 404, source: "server" },
  UPLOAD_INVALID: { status: 400, source: "server" },
  UPLOAD_TOO_LARGE: { status: 413, source: "server" },
  UPLOAD_TYPE_NOT_ALLOWED: { status: 415, source: "server" },
  PROCORE_NOT_CONNECTED: { status: 404, source: "server" },
  PROCORE_AUTH_EXPIRED: { status: 401, source: "server" },
  PROCORE_RATE_LIMITED: { status: 429, source: "server" },
  PROCORE_OAUTH_ERROR: { status: 400, source: "server" },
  PROCORE_OAUTH_STATE_INVALID: { status: 400, source: "server" },
  PROCORE_TOKEN_REFRESH_CONFLICT: { status: 409, source: "server" },
  UPSTREAM_UNREACHABLE: { status: 502, source: "server" },
  UPSTREAM_ERROR: { status: 502, source: "server" },
  EXTERNAL_SERVICE_ERROR: { status: 502, source: "server" },
  INSPECTION_NO_CANDIDATES: { status: null, source: "server" },
  INSPECTION_NO_FUSED_WINNER: { status: null, source: "server" },
  INSPECTION_NO_ANCHOR_BBOX: { status: null, source: "server" },
  INSPECTION_NO_MASTER_SHEET_LINE: { status: null, source: "server" },
  INSPECTION_NO_ANCHOR_INTERSECTING_LINE: { status: null, source: "server" },
  INSPECTION_INVALID_SCOPE: { status: null, source: "server" },
  MASTER_SHEET_GRAPH_MISSING: { status: null, source: "server" },
  MASTER_SHEET_LINES_NOT_PLACABLE: { status: null, source: "server" },
  INSPECTION_PLACEMENT_FAILED: { status: null, source: "server" },
  JOB_FAILED: { status: null, source: "server" },
  JOB_TIMEOUT: { status: null, source: "server" },
  AI_UNAVAILABLE: { status: 502, source: "server" },
  AI_DEGRADED: { status: null, source: "server" },
  IDEMPOTENCY_KEY_REQUIRED: { status: 400, source: "server" },
  REQUEST_IN_PROGRESS: { status: 409, source: "server" },
  RAG_EMBEDDING_FALLBACK: { status: null, source: "server" },
  PROCORE_MATCH_AI_FALLBACK: { status: null, source: "server" },
  NOTES_CONFLICT_CHECK_SKIPPED: { status: null, source: "server" },
  PROCORE_SYNC_ENQUEUE_FAILED: { status: null, source: "server" },
  PROCORE_TOKEN_REFRESH_FAILED: { status: null, source: "server" },
  NETWORK_ERROR: { status: null, source: "client" },
  NETWORK_OFFLINE: { status: null, source: "client" },
  TIMEOUT: { status: null, source: "client" },
  INVALID_RESPONSE: { status: null, source: "client" },
} as const;

export type ErrorCode = keyof typeof ERROR_CODES;

export function isErrorCode(value: string): value is ErrorCode {
  return Object.prototype.hasOwnProperty.call(ERROR_CODES, value);
}
