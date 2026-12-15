import { ApiError } from "@/lib/errors";

export type FieldErrorMap = Record<string, string>;

type ValidationField = {
  path?: unknown;
  message?: unknown;
  msg?: unknown;
  loc?: unknown;
};

/**
 * Map VALIDATION_ERROR details onto form field paths.
 * Returns matched field → message. Unmatched errors should fall back to a toast.
 */
export function mapValidationFields(error: unknown): {
  fields: FieldErrorMap;
  unmatched: string[];
} {
  const fields: FieldErrorMap = {};
  const unmatched: string[] = [];

  if (!(error instanceof ApiError) || error.code !== "VALIDATION_ERROR") {
    return { fields, unmatched };
  }

  const details = error.details;
  const list: unknown[] = Array.isArray(details)
    ? details
    : details &&
        typeof details === "object" &&
        Array.isArray((details as { fields?: unknown }).fields)
      ? ((details as { fields: unknown[] }).fields)
      : [];

  for (const item of list) {
    if (!item || typeof item !== "object") continue;
    const row = item as ValidationField;
    const message =
      (typeof row.message === "string" && row.message.trim()) ||
      (typeof row.msg === "string" && row.msg.trim()) ||
      "Invalid value";

    let path: string | null = null;
    if (typeof row.path === "string" && row.path.trim()) {
      path = row.path.trim();
    } else if (Array.isArray(row.loc) && row.loc.length > 0) {
      path = row.loc.filter((p) => typeof p === "string" || typeof p === "number").join(".");
    }

    if (path) fields[path] = message;
    else unmatched.push(message);
  }

  return { fields, unmatched };
}

/** Apply validation errors to a form; toast when nothing maps to a field. */
export function applyValidationErrors(
  error: unknown,
  setFieldError: (path: string, message: string) => void,
  toastUnmatched: (message: string) => void,
): boolean {
  if (!(error instanceof ApiError) || error.code !== "VALIDATION_ERROR") {
    return false;
  }
  const { fields, unmatched } = mapValidationFields(error);
  const paths = Object.keys(fields);
  for (const path of paths) {
    setFieldError(path, fields[path]!);
  }
  if (paths.length === 0) {
    toastUnmatched(unmatched[0] || error.message || "Some fields are invalid.");
  }
  return true;
}
