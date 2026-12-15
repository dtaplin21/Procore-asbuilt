import { useState } from "react";
import { AlertTriangle } from "lucide-react";
import { Link } from "wouter";

import { ApiError, getErrorMessage, getErrorRequestId } from "@/lib/errors";

export function ErrorState({
  title,
  error,
  fallback = "Something went wrong.",
}: {
  title: string;
  error: unknown;
  fallback?: string;
}) {
  const requestId = getErrorRequestId(error);
  const code = error instanceof ApiError ? error.code : undefined;
  const [copied, setCopied] = useState(false);
  const procoreAction =
    code === "PROCORE_NOT_CONNECTED"
      ? "Connect Procore"
      : code === "PROCORE_AUTH_EXPIRED"
        ? "Reconnect Procore"
        : null;

  return (
    <div
      className="flex min-h-[160px] flex-col items-center justify-center gap-2 p-6 text-center"
      data-testid="error-state"
      role="alert"
    >
      <AlertTriangle className="h-8 w-8 text-destructive" />
      <p className="text-sm font-medium">{title}</p>
      <p className="text-sm text-muted-foreground">{getErrorMessage(error, fallback)}</p>
      {procoreAction ? (
        <Link href="/settings" className="text-sm text-primary underline" data-testid="error-procore-action">
          {procoreAction}
        </Link>
      ) : null}
      {requestId ? (
        <button
          type="button"
          className="text-xs text-muted-foreground underline"
          data-testid="error-request-id"
          onClick={() => {
            void navigator.clipboard?.writeText(requestId).then(() => setCopied(true));
          }}
        >
          {copied ? "Copied request id" : `Request id: ${requestId}`}
        </button>
      ) : null}
    </div>
  );
}
