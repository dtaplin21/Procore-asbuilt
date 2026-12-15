import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ErrorBoundary } from "@/components/error-boundary";

function Boom(): never {
  throw new Error("render boom");
}

describe("ErrorBoundary", () => {
  it("shows Reload fallback and reloads on click", () => {
    const reload = vi.fn();
    vi.stubGlobal("location", { ...window.location, reload });

    // Suppress expected React error noise from the intentional throw.
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});

    render(
      <ErrorBoundary resetKey="a">
        <Boom />
      </ErrorBoundary>,
    );

    expect(screen.getByTestId("error-boundary-fallback")).toHaveTextContent(
      "Something went wrong",
    );
    fireEvent.click(screen.getByTestId("error-boundary-reload"));
    expect(reload).toHaveBeenCalled();
    spy.mockRestore();
  });
});
