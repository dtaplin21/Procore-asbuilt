import { useEffect, useId, useState, type FormEvent } from "react";
import { Loader2, Upload } from "lucide-react";

import { renameFile, splitFilename } from "@/lib/file_rename";

export type FileRenameConfirmProps = {
  file: File;
  uploading?: boolean;
  disabled?: boolean;
  submitLabel?: string;
  uploadingLabel?: string;
  onConfirm: (file: File) => void | Promise<void>;
  onCancel: () => void;
  testIdPrefix?: string;
};

/**
 * Compact inline confirmation bar shown after picking a local file so the user
 * can rename it (preserving its extension) before uploading.
 */
export function FileRenameConfirm({
  file,
  uploading = false,
  disabled = false,
  submitLabel = "Upload",
  uploadingLabel = "Uploading…",
  onConfirm,
  onCancel,
  testIdPrefix = "file-rename",
}: FileRenameConfirmProps) {
  const inputId = useId();
  const { stem, extension } = splitFilename(file.name);
  const [nameInput, setNameInput] = useState(stem);

  useEffect(() => {
    setNameInput(splitFilename(file.name).stem);
  }, [file]);

  const busy = uploading || disabled;

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    const renamed = renameFile(file, nameInput);
    void onConfirm(renamed);
  };

  return (
    <form
      onSubmit={handleSubmit}
      className="space-y-2 rounded-md border border-border bg-muted/40 p-3"
      data-testid={`${testIdPrefix}-form`}
    >
      <label
        htmlFor={inputId}
        className="block text-xs font-medium text-foreground"
      >
        File name
      </label>
      <div className="flex items-center gap-1.5">
        <input
          id={inputId}
          type="text"
          value={nameInput}
          onChange={(event) => setNameInput(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Escape" && !busy) {
              event.preventDefault();
              onCancel();
            }
          }}
          disabled={busy}
          autoFocus
          placeholder={stem}
          aria-label="File name"
          data-testid={`${testIdPrefix}-input`}
          className="min-w-0 flex-1 rounded-md border border-input bg-background px-2.5 py-1.5 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring disabled:opacity-60"
        />
        {extension ? (
          <span
            className="shrink-0 rounded border border-border bg-muted px-2 py-1.5 text-xs font-mono text-muted-foreground"
            data-testid={`${testIdPrefix}-extension`}
          >
            {extension}
          </span>
        ) : null}
      </div>
      <div className="flex items-center justify-end gap-2">
        <button
          type="button"
          onClick={onCancel}
          disabled={busy}
          data-testid={`${testIdPrefix}-cancel`}
          className="rounded-md border border-border bg-background px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted disabled:opacity-60"
        >
          Cancel
        </button>
        <button
          type="submit"
          disabled={busy}
          data-testid={`${testIdPrefix}-confirm`}
          className="inline-flex items-center rounded-md bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60"
        >
          {uploading ? (
            <>
              <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />
              {uploadingLabel}
            </>
          ) : (
            <>
              <Upload className="mr-1.5 h-3.5 w-3.5" />
              {submitLabel}
            </>
          )}
        </button>
      </div>
    </form>
  );
}

export default FileRenameConfirm;
