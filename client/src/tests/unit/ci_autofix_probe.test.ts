import { describe, expect, it } from "vitest";

// Deliberate failure used to exercise the CI Autofix workflow end-to-end.
// This file is expected to be removed after the autofix test completes.
describe("CI autofix probe", () => {
  it("adds two numbers", () => {
    expect(2 + 2).toBe(5);
  });
});
