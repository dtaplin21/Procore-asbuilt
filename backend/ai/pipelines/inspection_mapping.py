"""
Evidence -> regions -> drawing_overlays.

This is the pipeline referenced throughout the drawing-workspace refactor
plan (PR2 / PR3): it takes evidence submitted against an inspection run
(photos, field notes, PDFs with extracted text, etc.), maps that evidence
onto regions on the master drawing, and produces DrawingOverlay records
that the frontend renders via useDrawingOverlays / DrawingViewer.

Overlay records live in overlay_mapping.py and are re-exported here.
Two entry points are exposed:

  - map_evidence_to_overlay(EvidenceInput): the original text-only path,
    for evidence that's already plain text with a known bbox (e.g. a
    manually-typed field note pinned by hand to a location). Confidence-
    scored vocabulary tags only; no document parsing or location
    resolution.

  - map_document_to_overlays(DocumentEvidenceInput): the full pipeline —
    takes an actual uploaded file (PDF / image / photo), runs it through
    document_text_extraction -> positioned_term_extractor ->
    drawing_location_resolver, and produces one DrawingOverlayRecord per
    resolved location, with NO location guessed: documents that don't
    resolve come back tagged UNRESOLVED for human follow-up rather than
    silently dropped or mis-placed.

  - run_inspection_mapping(db, run): the persisted job. The steps live in
    inspection_run_job.py and are re-exported here.

This module is illustrative for the overlay-record helpers — it shows the
extraction/resolution integration points and the shape of the resulting
records. The real OCR backend (document_text_extraction.py) and the
visual-registration algorithm that produces a RegistrationTransform are
separate, out-of-scope integration points — see those modules' docstrings
for the adapter seams.
"""

from __future__ import annotations

from ai.pipelines.inspection_run_job import run_inspection_mapping
from ai.pipelines.overlay_mapping import (
    DocumentEvidenceInput,
    DrawingOverlayRecord,
    EvidenceInput,
    NormalizedEvidenceTags,
    UnresolvedEvidenceRecord,
    map_document_to_overlays,
    map_evidence_batch_to_overlays,
    map_evidence_to_overlay,
    normalize_evidence_text,
)

__all__ = [
    "DocumentEvidenceInput",
    "DrawingOverlayRecord",
    "EvidenceInput",
    "NormalizedEvidenceTags",
    "UnresolvedEvidenceRecord",
    "map_document_to_overlays",
    "map_evidence_batch_to_overlays",
    "map_evidence_to_overlay",
    "normalize_evidence_text",
    "run_inspection_mapping",
]
