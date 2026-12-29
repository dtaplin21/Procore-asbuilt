import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";

import App from "@/App";

function jsonResponse(body: unknown, status = 200) {
  return Promise.resolve(
    new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    }),
  );
}

describe("application auth gate", () => {
  beforeEach(() => {
    Object.defineProperty(window, "matchMedia", {
      writable: true,
      value: (query: string) => ({
        matches: false,
        media: query,
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        addListener: vi.fn(),
        removeListener: vi.fn(),
        dispatchEvent: vi.fn(),
      }),
    });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("shows the sign-in screen when auth is required and the visitor is unsigned", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/api/auth/session")) {
          return jsonResponse({
            auth_required: true,
            authenticated: false,
            user: null,
            companies: [],
          });
        }
        return jsonResponse({ error: { code: "UNAUTHENTICATED", message: "Please sign in." } }, 401);
      }),
    );

    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId("auth-title")).toHaveTextContent("Sign in");
    });
    expect(screen.queryByTestId("button-connect-procore")).not.toBeInTheDocument();
    expect(screen.queryByText("Connect Procore")).not.toBeInTheDocument();
  });

  it("keeps the open app when auth is not required", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/api/auth/session")) {
          return jsonResponse({
            auth_required: false,
            authenticated: false,
            user: null,
            companies: [],
          });
        }
        if (url.includes("/api/procore/session")) {
          return jsonResponse({
            connected: false,
            procore_user_id: null,
            active_company_id: null,
          });
        }
        if (url.includes("/api/projects")) {
          return jsonResponse({ items: [], total: 0, limit: 50, offset: 0 });
        }
        return jsonResponse({});
      }),
    );

    render(<App />);

    await waitFor(() => {
      expect(screen.queryByTestId("auth-title")).not.toBeInTheDocument();
    });
  });
});
