import { describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/errors";
import { applyValidationErrors, mapValidationFields } from "@/lib/validation_errors";

describe("validation_errors", () => {
  it("maps details.fields paths onto form fields", () => {
    const err = new ApiError({
      status: 422,
      code: "VALIDATION_ERROR",
      message: "Invalid",
      details: {
        fields: [
          { path: "inspectionNumber", message: "Required" },
          { path: "result", message: "Pick Pass or Fail" },
        ],
      },
    });
    expect(mapValidationFields(err).fields).toEqual({
      inspectionNumber: "Required",
      result: "Pick Pass or Fail",
    });
  });

  it("toasts only when no field matches", () => {
    const setFieldError = vi.fn();
    const toastUnmatched = vi.fn();
    applyValidationErrors(
      new ApiError({
        status: 422,
        code: "VALIDATION_ERROR",
        message: "Some fields are invalid.",
        details: { fields: [{ message: "bad payload" }] },
      }),
      setFieldError,
      toastUnmatched,
    );
    expect(setFieldError).not.toHaveBeenCalled();
    expect(toastUnmatched).toHaveBeenCalledWith("bad payload");
  });
});
