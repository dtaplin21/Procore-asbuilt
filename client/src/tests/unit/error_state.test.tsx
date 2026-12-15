import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Router } from "wouter";
import { memoryLocation } from "wouter/memory-location";

import { ErrorState } from "@/components/error-state";
import { ApiError } from "@/lib/errors";

function renderError(error: unknown, onRetry?: () => void) {
  const { hook } = memoryLocation({ path: "/objects" });
  return render(
    <Router hook={hook}>
      <ErrorState title="Could not load" error={error} onRetry={onRetry} />
    </Router>,
  );
}

describe("ErrorState Procore actions", () => {
  it("shows Connect Procore empty state for PROCORE_NOT_CONNECTED", () => {
    renderError(
      new ApiError({
        status: 404,
        code: "PROCORE_NOT_CONNECTED",
        message: "No Procore connection found",
      }),
    );
    expect(screen.getByTestId("error-state-procore-empty")).toBeInTheDocument();
    expect(screen.getByTestId("error-procore-action")).toHaveTextContent("Connect Procore");
    expect(screen.getByTestId("error-procore-action")).toHaveAttribute("href", "/settings");
  });

  it("shows Reconnect Procore for PROCORE_AUTH_EXPIRED", () => {
    renderError(
      new ApiError({
        status: 401,
        code: "PROCORE_AUTH_EXPIRED",
        message: "Procore authorization expired",
      }),
    );
    expect(screen.getByTestId("error-procore-action")).toHaveTextContent("Reconnect Procore");
  });

  it("hides the Procore action for other errors and supports retry", () => {
    const onRetry = vi.fn();
    renderError(
      new ApiError({
        status: 404,
        code: "NOT_FOUND",
        message: "Missing",
        requestId: "req-9",
      }),
      onRetry,
    );
    expect(screen.queryByTestId("error-procore-action")).toBeNull();
    expect(screen.getByTestId("error-request-id")).toHaveTextContent("req-9");
    fireEvent.click(screen.getByTestId("error-retry"));
    expect(onRetry).toHaveBeenCalled();
  });
});
