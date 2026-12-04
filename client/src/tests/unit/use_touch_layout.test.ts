import { renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { prefersTouchLayout, useTouchLayout } from "@/hooks/use_touch_layout";

function mockMatch(matches: boolean) {
  vi.stubGlobal(
    "matchMedia",
    vi.fn().mockImplementation((query: string) => ({
      matches,
      media: query,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  );
}

describe("useTouchLayout", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("keeps the desktop sidebar when the pointer is a mouse on a wide screen", () => {
    mockMatch(false);
    expect(prefersTouchLayout()).toBe(false);
    const { result } = renderHook(() => useTouchLayout());
    expect(result.current).toBe(false);
  });

  it("uses the touch shell for a finger or a narrow window", () => {
    mockMatch(true);
    expect(prefersTouchLayout()).toBe(true);
    const { result } = renderHook(() => useTouchLayout());
    expect(result.current).toBe(true);
  });
});
