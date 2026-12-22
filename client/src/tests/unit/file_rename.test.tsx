import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

import {
  buildRenamedFilename,
  renameFile,
  splitFilename,
} from "@/lib/file_rename";
import { FileRenameConfirm } from "@/components/uploads/FileRenameConfirm";

describe("file_rename helpers", () => {
  it("splits standard, multi-dot, and extensionless filenames", () => {
    expect(splitFilename("sheet-A101.pdf")).toEqual({
      stem: "sheet-A101",
      extension: ".pdf",
    });
    expect(splitFilename("plan.v2.final.png")).toEqual({
      stem: "plan.v2.final",
      extension: ".png",
    });
    expect(splitFilename("README")).toEqual({
      stem: "README",
      extension: "",
    });
    expect(splitFilename(".hidden")).toEqual({
      stem: ".hidden",
      extension: "",
    });
  });

  it("preserves extension when renaming without typing it", () => {
    expect(buildRenamedFilename("sheet.pdf", "Ground Floor Plan")).toBe(
      "Ground Floor Plan.pdf",
    );
  });

  it("does not duplicate extension when user includes it", () => {
    expect(buildRenamedFilename("sheet.pdf", "Ground Floor.PDF")).toBe(
      "Ground Floor.PDF",
    );
  });

  it("falls back to original filename when input is blank", () => {
    expect(buildRenamedFilename("sheet.pdf", "   ")).toBe("sheet.pdf");
  });

  it("strips path separators from custom names", () => {
    expect(buildRenamedFilename("sheet.pdf", "../foo/bar\\baz")).toBe(
      "..foobarbaz.pdf",
    );
  });

  it("returns original File instance when unchanged, or a renamed File", () => {
    const original = new File(["hello"], "sheet.pdf", {
      type: "application/pdf",
      lastModified: 123456,
    });

    expect(renameFile(original, "sheet")).toBe(original);

    const renamed = renameFile(original, "Level 2 Plan");
    expect(renamed).not.toBe(original);
    expect(renamed.name).toBe("Level 2 Plan.pdf");
    expect(renamed.type).toBe("application/pdf");
    expect(renamed.lastModified).toBe(123456);
    expect(renamed.size).toBe(original.size);
  });
});

describe("FileRenameConfirm", () => {
  it("submits a renamed File preserving its extension", () => {
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    const original = new File(["pdf"], "raw_scan_001.pdf", {
      type: "application/pdf",
    });

    render(
      <FileRenameConfirm
        file={original}
        onConfirm={onConfirm}
        onCancel={onCancel}
      />,
    );

    const input = screen.getByTestId("file-rename-input") as HTMLInputElement;
    expect(input.value).toBe("raw_scan_001");
    expect(screen.getByTestId("file-rename-extension")).toHaveTextContent(".pdf");

    fireEvent.change(input, { target: { value: "Building A Inspection" } });
    fireEvent.click(screen.getByTestId("file-rename-confirm"));

    expect(onConfirm).toHaveBeenCalledTimes(1);
    const submittedFile = onConfirm.mock.calls[0][0] as File;
    expect(submittedFile).toBeInstanceOf(File);
    expect(submittedFile.name).toBe("Building A Inspection.pdf");
    expect(submittedFile.type).toBe("application/pdf");
  });

  it("calls onCancel when Cancel is clicked", () => {
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    const original = new File(["pdf"], "report.pdf", {
      type: "application/pdf",
    });

    render(
      <FileRenameConfirm
        file={original}
        onConfirm={onConfirm}
        onCancel={onCancel}
      />,
    );

    fireEvent.click(screen.getByTestId("file-rename-cancel"));
    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(onConfirm).not.toHaveBeenCalled();
  });
});
