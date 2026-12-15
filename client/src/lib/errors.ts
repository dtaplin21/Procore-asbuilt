import type { ErrorCode } from "./errorCodes";

export class ApiError extends Error {
  readonly status: number; // 0 for network/client-side errors
  readonly code: ErrorCode | string;
  readonly details?: unknown;
  readonly requestId?: string;

  constructor(opts: {
    status: number;
    code: string;
    message: string;
    details?: unknown;
    requestId?: string;
  }) {
    super(opts.message);
    this.name = "ApiError";
    this.status = opts.status;
    this.code = opts.code;
    this.details = opts.details;
    this.requestId = opts.requestId;
  }

  get isRetryable(): boolean {
    return (
      this.status === 0 ||
      this.status === 429 ||
      this.status === 502 ||
      this.status === 503 ||
      this.status === 504
    );
  }
}

const FALLBACK = "Something went wrong. Please try again.";

const MESSAGE_OVERRIDES: Partial<Record<string, string>> = {
  NETWORK_OFFLINE: "You're offline. Check your connection and try again.",
  NETWORK_ERROR: "Couldn't reach the server. Check your connection.",
  TIMEOUT: "The request timed out. Try again.",
};

/** Prefer ApiError overrides / message; optional fallback for non-Error values. */
export function getErrorMessage(err: unknown, fallback: string = FALLBACK): string {
  if (err instanceof ApiError) {
    return MESSAGE_OVERRIDES[err.code] ?? err.message ?? fallback;
  }
  if (err instanceof Error && err.message) return err.message;
  if (
    err &&
    typeof err === "object" &&
    "message" in err &&
    typeof (err as { message: unknown }).message === "string" &&
    (err as { message: string }).message.trim()
  ) {
    return (err as { message: string }).message;
  }
  return fallback;
}

export function getErrorRequestId(error: unknown): string | undefined {
  if (error instanceof ApiError && error.requestId) {
    return error.requestId;
  }
  return undefined;
}
