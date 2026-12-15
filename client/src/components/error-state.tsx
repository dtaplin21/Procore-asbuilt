import { useState } from "react";
import { AlertTriangle, RefreshCw } from "lucide-react";
import { Link } from "wouter";

import { Button } from "@/components/ui/button";
import { ApiError, getErrorMessage, getErrorRequestId } from "@/lib/errors";

export function ErrorState({
  title,
  error,
  fallback = "Something went wrong.",
  onRetry,
}: {
  title: string;
  error: unknown;
  fallback?: string;
  onRetry?: () => void;
}) {
  const requestId = getErrorRequestId(error);
  const code = error instanceof ApiError ? error.code : undefined;
  const [copied, setCopied] = useState(false);

  // PROCORE_NOT_CONNECTED is an empty state with a Connect CTA, not a hard error.
  if (code === "PROCORE_NOT_CONNECTED") {
    return (
      <div
        className="flex min-h-[160px] flex-col items-center justify-center gap-3 p-6 text-center"
        data-testid="error-state-procore-empty"
      >
        <p className="text-sm font-medium">{title}</p>
        <p className="text-sm text-muted-foreground">
          Connect your Procore account to sync inspections and projects.
        </p>
        <Link
          href="/settings"
          className="text-sm text-primary underline"
          data-testid="error-procore-action"
        >
          Connect Procore
        </Link>
      </div>
    );
  }

  const procoreAction =
    code === "PROCORE_AUTH_EXPIRED" ? "Reconnect Procore" : null;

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
        <Link
          href="/settings"
          className="text-sm text-primary underline"
          data-testid="error-procore-action"
        >
          {procoreAction}
        </Link>
      ) : null}
      {onRetry ? (
        <Button
          type="button"
          variant="outline"
          size="sm"
          className="mt-1"
          data-testid="error-retry"
          onClick={onRetry}
        >
          <RefreshCw className="mr-2 h-3.5 w-3.5" />
          Try again
        </Button>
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
