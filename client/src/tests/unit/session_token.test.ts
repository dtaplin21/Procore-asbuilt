import { Capacitor } from "@capacitor/core";
import { afterEach, describe, expect, it, vi } from "vitest";

import { apiFetch } from "@/lib/api/http";
import {
  clearSessionToken,
  readSessionToken,
  writeSessionToken,
} from "@/lib/session_token";

describe("persisted session token", () => {
  afterEach(() => {
    clearSessionToken();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("stores and clears the session token", () => {
    writeSessionToken("abc.def");
    expect(readSessionToken()).toBe("abc.def");
    clearSessionToken();
    expect(readSessionToken()).toBeNull();
  });

  it("sends the stored token as a Bearer header", async () => {
    writeSessionToken("session-token");
    const fetchMock = vi.fn().mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await apiFetch("/api/auth/session");

    const init = fetchMock.mock.calls[0]?.[1] as RequestInit;
    const headers = new Headers(init.headers);
    expect(headers.get("Authorization")).toBe("Bearer session-token");
    expect(init.credentials).toBe("include");
  });

  it("sets Origin on native requests so the API CSRF gate can allow them", async () => {
    vi.spyOn(Capacitor, "isNativePlatform").mockReturnValue(true);
    const fetchMock = vi.fn().mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await apiFetch("/api/auth/signin", { method: "POST" });

    const init = fetchMock.mock.calls[0]?.[1] as RequestInit;
    const headers = new Headers(init.headers);
    expect(headers.get("Origin")).toBe(window.location.origin);
  });
});
