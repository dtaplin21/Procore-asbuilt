type UploadToastFields = {
  overlays_created: number;
  unresolved_count: number;
  untagged_region_count: number;
};

/** User-facing upload summary after an inspection document is stored. */
export function formatEvidenceUploadToastDescription(
  runId: number,
  response: UploadToastFields,
): string {
  void response;
  return `Run #${runId} was stored.`;
}
