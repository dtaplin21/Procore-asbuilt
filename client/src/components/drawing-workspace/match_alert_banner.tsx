interface Props {
  evidenceId: string;
  drawingId?: string;
  runId?: string | null;
  /** When the inspection run failed, show the stored error. */
  runErrorMessage?: string | null;
}

export function MatchAlertBanner({
  evidenceId: _evidenceId,
  drawingId: _drawingId,
  runId: _runId,
  runErrorMessage,
}: Props) {
  const trimmedRunError = runErrorMessage?.trim();
  if (!trimmedRunError) {
    return null;
  }

  return (
    <div
      role="alert"
      data-testid="match-alert-banner"
      className="mb-2 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive"
    >
      {trimmedRunError}
    </div>
  );
}
