import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Router } from "wouter";
import { memoryLocation } from "wouter/memory-location";

import { ErrorState } from "@/components/error-state";
import { ApiError } from "@/lib/errors";

function renderError(error: unknown) {
  const { hook } = memoryLocation({ path: "/objects" });
  return render(
    <Router hook={hook}>
      <ErrorState title="Could not load" error={error} />
    </Router>,
  );
}

describe("ErrorState Procore actions", () => {
  it("shows Connect Procore for PROCORE_NOT_CONNECTED", () => {
    renderError(new ApiError("No Procore connection found", { code: "PROCORE_NOT_CONNECTED" }));
    expect(screen.getByTestId("error-procore-action")).toHaveTextContent("Connect Procore");
    expect(screen.getByTestId("error-procore-action")).toHaveAttribute("href", "/settings");
  });

  it("shows Reconnect Procore for PROCORE_AUTH_EXPIRED", () => {
    renderError(new ApiError("Procore authorization expired", { code: "PROCORE_AUTH_EXPIRED" }));
    expect(screen.getByTestId("error-procore-action")).toHaveTextContent("Reconnect Procore");
  });

  it("hides the Procore action for other errors", () => {
    renderError(new ApiError("Missing", { code: "NOT_FOUND" }));
    expect(screen.queryByTestId("error-procore-action")).toBeNull();
  });
});
