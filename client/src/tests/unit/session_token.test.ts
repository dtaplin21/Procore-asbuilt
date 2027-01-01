import { Capacitor } from "@capacitor/core";
import { afterEach, describe, expect, it, vi } from "vitest";

import { apiFetch } from "@/lib/api/http";
import { nativeHttp } from "@/lib/api/native_http";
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

  it("sends Origin on native HTTP so the API CSRF gate can allow sign-in", async () => {
    vi.spyOn(Capacitor, "isNativePlatform").mockReturnValue(true);
    const requestMock = vi.spyOn(nativeHttp, "request").mockResolvedValue({
      data: { authenticated: true },
      status: 200,
      headers: { "Content-Type": "application/json" },
      url: "https://procore-integrator-api.onrender.com/api/auth/signin",
    });
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    const response = await apiFetch("/api/auth/signin", {
      method: "POST",
      body: JSON.stringify({ email: "qc@example.com", password: "secret" }),
    });

    expect(fetchMock).not.toHaveBeenCalled();
    expect(requestMock).toHaveBeenCalledTimes(1);
    const options = requestMock.mock.calls[0]?.[0];
    const sent = new Headers(options?.headers);
    expect(sent.get("Origin")).toBe(window.location.origin);
    expect(sent.get("Referer")).toBe(`${window.location.origin}/`);
    expect(await response.json()).toEqual({ authenticated: true });
  });
});
