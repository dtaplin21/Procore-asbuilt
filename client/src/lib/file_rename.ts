/**
 * Helpers for renaming locally selected `File` objects before upload while
 * preserving their original file extension.
 */

export function splitFilename(filename: string): {
  stem: string;
  extension: string;
} {
  const lastDot = filename.lastIndexOf(".");
  // No dot, leading dot (e.g. ".env"), or trailing dot (e.g. "file.") -> no extension
  if (lastDot <= 0 || lastDot === filename.length - 1) {
    return { stem: filename, extension: "" };
  }
  return {
    stem: filename.slice(0, lastDot),
    extension: filename.slice(lastDot),
  };
}

/**
 * Build the final upload filename from a user-edited name and the original
 * filename. Strips path separators, falls back to the original filename if
 * blank, and preserves the original extension if not already present.
 */
export function buildRenamedFilename(
  originalFilename: string,
  customInput: string,
): string {
  const cleaned = customInput.replace(/[/\\]+/g, "").trim();
  if (!cleaned) {
    return originalFilename;
  }

  const { extension } = splitFilename(originalFilename);
  if (
    extension &&
    !cleaned.toLowerCase().endsWith(extension.toLowerCase())
  ) {
    return `${cleaned}${extension}`;
  }

  return cleaned;
}

/**
 * Return a `File` with the renamed filename, or the original `File` if the
 * name is unchanged.
 */
export function renameFile(file: File, customInput: string): File {
  const nextName = buildRenamedFilename(file.name, customInput);
  if (nextName === file.name) {
    return file;
  }
  return new File([file], nextName, {
    type: file.type,
    lastModified: file.lastModified,
  });
}
