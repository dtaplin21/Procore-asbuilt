export class ApiError extends Error {
  status: number;
  code: string;
  details?: Record<string, unknown>;
  requestId?: string;

  constructor(
    message: string,
    options?: {
      status?: number;
      code?: string;
      details?: Record<string, unknown>;
      requestId?: string;
    },
  ) {
    super(message);
    this.name = "ApiError";
    this.status = options?.status ?? 0;
    this.code = options?.code ?? "INVALID_RESPONSE";
    this.details = options?.details;
    this.requestId = options?.requestId;
  }
}

export function getErrorMessage(error: unknown, fallback = "Something went wrong."): string {
  if (error instanceof Error && error.message) {
    return error.message;
  }
  return fallback;
}

export function getErrorRequestId(error: unknown): string | undefined {
  if (error instanceof ApiError && error.requestId) {
    return error.requestId;
  }
  return undefined;
}
