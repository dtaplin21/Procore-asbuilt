import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { ERROR_CODES } from "@/lib/errorCodes";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../../..");

function parseBackendRegistry(source: string): Record<string, { status: number | null; source: string }> {
  const block = source.match(/ERROR_REGISTRY[^=]*=\s*\{([\s\S]*?)\n\}/);
  if (!block) {
    throw new Error("ERROR_REGISTRY missing from backend/errors.py");
  }
  const entries: Record<string, { status: number | null; source: string }> = {};
  const entry =
    /"([A-Z0-9_]+)":\s*\{\s*"status":\s*(None|\d+),\s*"source":\s*"(server|client)"\s*\}/g;
  let match: RegExpExecArray | null;
  while ((match = entry.exec(block[1])) !== null) {
    entries[match[1]] = {
      status: match[2] === "None" ? null : Number(match[2]),
      source: match[3],
    };
  }
  return entries;
}

describe("error code registry", () => {
  it("matches backend/errors.py", () => {
    const backend = parseBackendRegistry(
      readFileSync(path.join(repoRoot, "backend/errors.py"), "utf8"),
    );
    expect(backend).toEqual(ERROR_CODES);
  });

  it("keeps client-only codes off the server", () => {
    for (const code of ["NETWORK_ERROR", "NETWORK_OFFLINE", "TIMEOUT", "INVALID_RESPONSE"] as const) {
      expect(ERROR_CODES[code].source).toBe("client");
    }
  });
});
