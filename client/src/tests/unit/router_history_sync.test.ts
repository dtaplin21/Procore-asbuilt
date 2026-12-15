import { afterEach, describe, expect, it, vi } from "vitest";

import { installRouterHistorySync } from "@/lib/router_history_sync";

describe("installRouterHistorySync", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("notifies React Router when a navigation leaves no router state", () => {
    const target = window;
    const seen: string[] = [];
    const onPop = () => seen.push("pop");
    target.addEventListener("popstate", onPop);

    installRouterHistorySync(target);
    history.replaceState(null, "", "/objects?projectId=2&drawingId=8");
    target.dispatchEvent(new Event("replaceState"));

    expect(seen).toEqual(["pop"]);
    target.removeEventListener("popstate", onPop);
  });

  it("does not re-notify React Router for its own history writes", () => {
    const target = window;
    const seen: string[] = [];
    const onPop = () => seen.push("pop");
    target.addEventListener("popstate", onPop);

    installRouterHistorySync(target);
    history.replaceState({ idx: 0, key: "default", usr: null }, "", "/objects");
    target.dispatchEvent(new Event("replaceState"));

    expect(seen).toEqual([]);
    target.removeEventListener("popstate", onPop);
  });
});
