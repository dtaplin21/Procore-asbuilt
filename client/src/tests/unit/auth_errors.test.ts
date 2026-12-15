import { afterEach, describe, expect, it, vi } from "vitest";

import {
  __resetAuthErrorStateForTests,
  handleGlobalApiError,
  PROCORE_AUTH_EXPIRED_EVENT,
} from "@/lib/auth_errors";
import { ApiError } from "@/lib/errors";

describe("handleGlobalApiError", () => {
  afterEach(() => {
    __resetAuthErrorStateForTests();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("clears session and redirects once for UNAUTHENTICATED", () => {
    const assign = vi.fn();
    vi.stubGlobal("location", {
      pathname: "/objects",
      assign,
    });
    const removeItem = vi.fn();
    vi.stubGlobal("localStorage", {
      removeItem,
      getItem: vi.fn(),
      setItem: vi.fn(),
    });

    const err = new ApiError({
      status: 401,
      code: "UNAUTHENTICATED",
      message: "Sign in required",
    });
    expect(handleGlobalApiError(err)).toBe(true);
    expect(removeItem).toHaveBeenCalledWith("procore_user_id");
    expect(assign).toHaveBeenCalledWith("/settings");

    // Debounced — second call does not redirect again immediately.
    handleGlobalApiError(err);
    expect(assign).toHaveBeenCalledTimes(1);
  });

  it("emits reconnect event for PROCORE_AUTH_EXPIRED without clearing session", () => {
    const removeItem = vi.fn();
    vi.stubGlobal("localStorage", { removeItem, getItem: vi.fn(), setItem: vi.fn() });
    const listener = vi.fn();
    window.addEventListener(PROCORE_AUTH_EXPIRED_EVENT, listener);

    const handled = handleGlobalApiError(
      new ApiError({
        status: 401,
        code: "PROCORE_AUTH_EXPIRED",
        message: "expired",
      }),
    );
    expect(handled).toBe(false);
    expect(removeItem).not.toHaveBeenCalled();
    expect(listener).toHaveBeenCalled();
    window.removeEventListener(PROCORE_AUTH_EXPIRED_EVENT, listener);
  });
});
