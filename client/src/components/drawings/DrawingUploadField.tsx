import { useEffect, useRef, useState } from "react";
import type { DrawingResponse } from "@shared/schema";
import { useUploadProjectDrawing } from "@/hooks/use_upload_project_drawing";
import { FileRenameConfirm } from "@/components/uploads/FileRenameConfirm";

export type DrawingUploadFieldProps = {
  projectId: number;
  /** When false, clears pending/error state (e.g. parent modal closed). */
  isActive: boolean;
  onUploaded: (drawing: DrawingResponse) => void | Promise<void>;
  /** Optional: parent can combine with other loading flags (e.g. compare in progress). */
  onUploadingChange?: (uploading: boolean) => void;
  disabled?: boolean;
  fileInputTestId?: string;
  /** Helper text under the button. */
  description?: string;
};

/**
 * File picker + upload using {@link useUploadProjectDrawing}.
 * POSTs to `/api/projects/.../drawings` as a master sheet upload.
 */
export default function DrawingUploadField({
  projectId,
  isActive,
  onUploaded,
  onUploadingChange,
  disabled = false,
  fileInputTestId = "drawing-upload-file-input",
  description = "PDF or image. The file is added to this project as a master sheet.",
}: DrawingUploadFieldProps) {
  const fileInputRef = useRef<HTMLInputElement>(null);
  const prevProjectIdRef = useRef<number | null>(null);
  const [pendingFile, setPendingFile] = useState<File | null>(null);
  const { uploading, uploadError, uploadDrawing, reset } = useUploadProjectDrawing();

  const clearFileInput = () => {
    const el = fileInputRef.current;
    if (el) el.value = "";
  };

  useEffect(() => {
    if (!isActive) {
      setPendingFile(null);
      reset();
      clearFileInput();
    }
  }, [isActive, reset]);

  useEffect(() => {
    if (prevProjectIdRef.current === null) {
      prevProjectIdRef.current = projectId;
      return;
    }
    if (prevProjectIdRef.current !== projectId) {
      prevProjectIdRef.current = projectId;
      setPendingFile(null);
      reset();
      clearFileInput();
    }
  }, [projectId, reset]);

  useEffect(() => {
    onUploadingChange?.(uploading);
  }, [uploading, onUploadingChange]);

  const handlePickFile = () => {
    fileInputRef.current?.click();
  };

  const handleFileChange = (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file || !(file instanceof File)) return;
    reset();
    setPendingFile(file);
  };

  const handleConfirmUpload = (file: File) => {
    reset();
    void (async () => {
      try {
        const drawing = await uploadDrawing(projectId, file);
        await Promise.resolve(onUploaded(drawing));
        setPendingFile(null);
        reset();
        clearFileInput();
      } catch {
        // uploadError is set on the hook
      }
    })();
  };

  const controlsDisabled = disabled || uploading;

  return (
    <div className="space-y-3">
      <input
        ref={fileInputRef}
        type="file"
        accept="application/pdf,image/*"
        className="hidden"
        data-testid={fileInputTestId}
        aria-label="Upload drawing file"
        onChange={handleFileChange}
        disabled={controlsDisabled}
      />
      <button
        type="button"
        onClick={handlePickFile}
        disabled={controlsDisabled}
        className="rounded-md border border-border bg-background px-4 py-2 text-sm font-medium text-foreground hover:bg-muted disabled:opacity-60"
      >
        {uploading ? "Uploading…" : pendingFile ? "Choose a different file…" : "Choose file…"}
      </button>
      {pendingFile ? (
        <FileRenameConfirm
          file={pendingFile}
          uploading={uploading}
          disabled={disabled}
          submitLabel="Upload drawing"
          onConfirm={handleConfirmUpload}
          onCancel={() => {
            setPendingFile(null);
            reset();
          }}
          testIdPrefix="drawing-field-rename"
        />
      ) : null}
      <p className="text-xs text-muted-foreground">{description}</p>
      {uploadError ? (
        <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">
          {uploadError}
        </div>
      ) : null}
    </div>
  );
}
