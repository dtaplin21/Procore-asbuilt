"""Turn evidence text and uploaded documents into overlay records.

These records are not database rows. The inspection-run job in
inspection_mapping.py writes overlay rows after a run is classified.
The record types and map functions are re-exported from inspection_mapping
so existing callers keep the same import path.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from sqlalchemy.orm import Session

from ai.pipelines.date_extractor import extract_inspection_date, extract_primary_date
from ai.pipelines.document_text_extraction import ExtractedDocument, extract_document
from ai.pipelines.drawing_location_resolver import (
    MasterRegion,
    RegistrationTransform,
    ResolutionMethod,
    ResolvedLocation,
    resolve_locations_per_term,
)
from ai.pipelines.location_match_orchestrator import (
    LocationMatchResult,
    resolve_evidence_location,
)
from ai.pipelines.positioned_term_extractor import PositionedTerm, extract_positioned_terms
from ai.pipelines.resolution_vocab import RESOLUTION_VOCAB_CATEGORIES
from ai.pipelines.term_extractor import (
    ExtractedTerm,
    extract_terms,
    overall_confidence_label,
)
from services.inspection_vocabulary import VocabCategory



@dataclass
class EvidenceInput:
    """Raw evidence submitted against an inspection run, prior to mapping."""

    evidence_id: str
    inspection_run_id: str
    drawing_id: str
    note_text: str
    # bbox of the region this evidence was captured against, if already
    # known (e.g. from a photo's pinned location on the master drawing).
    # If None, region inference is out of scope for this module.
    bbox: tuple[float, float, float, float] | None = None


@dataclass
class NormalizedEvidenceTags:
    """The result of running evidence text through the vocabulary
    extractor — what used to be unstructured note text, now classified
    into the controlled taxonomy categories.
    """

    inspection_types: list[str] = field(default_factory=list)
    inspection_statuses: list[str] = field(default_factory=list)
    locations: list[str] = field(default_factory=list)
    trades: list[str] = field(default_factory=list)
    field_conditions: list[str] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)
    markup_terms: list[str] = field(default_factory=list)
    raw_terms: list[ExtractedTerm] = field(default_factory=list)
    confidence_label: str = "Low Confidence"

    def to_dict(self) -> dict:
        return {
            "inspectionTypes": self.inspection_types,
            "inspectionStatuses": self.inspection_statuses,
            "locations": self.locations,
            "trades": self.trades,
            "fieldConditions": self.field_conditions,
            "actions": self.actions,
            "markupTerms": self.markup_terms,
            "confidenceLabel": self.confidence_label,
        }


@dataclass
class DrawingOverlayRecord:
    """Shape mirrors the DrawingOverlay model from the refactor plan
    (backend/models/models.py) — inspection_run_id is required per the
    PR7 schema cleanup (the diff_id branch of the old XOR constraint is
    gone), plus the normalized vocabulary tags this module adds.

    Two distinct timestamps are tracked, deliberately not collapsed into
    one:
      - inspection_date: the date the inspection was PERFORMED, as stated
        in the document itself (extracted via date_extractor.py). None
        if the document doesn't state one.
      - uploaded_at: when this record was created in our system (i.e.
        when the file was submitted). Always set, automatically.
    These tell two different submissions apart even when they resolve to
    the same location/label — e.g. a re-inspection of the same spot a
    week later produces a new record with a new inspection_date and a
    new uploaded_at, rather than being indistinguishable from the first.
    """

    id: str
    drawing_id: str
    inspection_run_id: str
    bbox: tuple[float, float, float, float] | None
    label: str
    severity: str
    tags: NormalizedEvidenceTags
    inspection_date: date | None
    uploaded_at: datetime
    region_id: str | None = None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "drawingId": self.drawing_id,
            "inspectionRunId": self.inspection_run_id,
            "bbox": list(self.bbox) if self.bbox is not None else None,
            "label": self.label,
            "severity": self.severity,
            "tags": self.tags.to_dict(),
            "inspectionDate": (
                self.inspection_date.isoformat() if self.inspection_date else None
            ),
            "uploadedAt": self.uploaded_at.isoformat(),
            "regionId": self.region_id,
        }


_CATEGORY_TO_TAGS_FIELD: dict[VocabCategory, str] = {
    VocabCategory.INSPECTION_TYPE: "inspection_types",
    VocabCategory.INSPECTION_STATUS: "inspection_statuses",
    VocabCategory.LOCATION_TERM: "locations",
    VocabCategory.TRADE_TERM: "trades",
    VocabCategory.FIELD_CONDITION_TERM: "field_conditions",
    VocabCategory.INSPECTION_ACTION_TERM: "actions",
    VocabCategory.MARKUP_TERM: "markup_terms",
}


def normalize_evidence_text(note_text: str) -> NormalizedEvidenceTags:
    """The integration point: run evidence free text through the
    controlled-vocabulary extractor and bucket results into the
    NormalizedEvidenceTags shape consumed by overlay/finding construction.
    """
    terms = extract_terms(note_text, categories=RESOLUTION_VOCAB_CATEGORIES)
    grouped: dict[str, list[ExtractedTerm]] = {}
    for term in terms:
        grouped.setdefault(term.category.value, []).append(term)

    tags = NormalizedEvidenceTags(raw_terms=terms)
    for category, field_name in _CATEGORY_TO_TAGS_FIELD.items():
        canonicals = [t.canonical for t in grouped.get(category.value, [])]
        deduped = list(dict.fromkeys(canonicals))
        setattr(tags, field_name, deduped)

    tags.confidence_label = overall_confidence_label(terms)
    return tags


def _severity_from_tags(tags: NormalizedEvidenceTags) -> str:
    """Best-effort severity classification from normalized field-condition
    and status tags. Deliberately conservative: anything implying rework
    (Reject / Repair / Replace / Correct) outranks a plain "Pending".
    """
    high_severity_terms = {"Rejected", "Failed", "Repair", "Replace", "Correct"}
    if any(t in high_severity_terms for t in tags.inspection_statuses):
        return "high"
    if any(t in high_severity_terms for t in tags.field_conditions):
        return "high"
    if "Deferred" in tags.inspection_statuses or "Pending" in tags.inspection_statuses:
        return "medium"
    return "info"


def map_evidence_to_overlay(evidence: EvidenceInput) -> DrawingOverlayRecord:
    """Map a single piece of evidence onto a DrawingOverlay record.

    This is the function PR2/PR3 wires the evidence-upload flow into
    (see client/src/hooks/use-inspection-runs.ts on the frontend, and
    backend/api/routes/evidence.py, which should call this — or an async
    job wrapping it — on evidence submission).
    """
    tags = normalize_evidence_text(evidence.note_text)
    severity = _severity_from_tags(tags)
    inspection_date = extract_primary_date(evidence.note_text)

    label = tags.inspection_types[0] if tags.inspection_types else "Inspection finding"
    if tags.locations:
        label = f"{label} — {tags.locations[0]}"

    return DrawingOverlayRecord(
        id=f"overlay_{evidence.evidence_id}",
        drawing_id=evidence.drawing_id,
        inspection_run_id=evidence.inspection_run_id,
        bbox=evidence.bbox,
        label=label,
        severity=severity,
        tags=tags,
        inspection_date=inspection_date,
        uploaded_at=datetime.now(timezone.utc),
    )


def map_evidence_batch_to_overlays(
    evidence_items: list[EvidenceInput],
) -> list[DrawingOverlayRecord]:
    """Batch entry point — used when an inspection run closes out with
    multiple pieces of evidence at once.
    """
    return [map_evidence_to_overlay(item) for item in evidence_items]


# ---------------------------------------------------------------------------
# Document pipeline — PDFs, images, photos
# ---------------------------------------------------------------------------


@dataclass
class DocumentEvidenceInput:
    """Raw evidence submitted as an actual file (PDF, scanned PDF, photo)
    against an inspection run. This is the input to the full pipeline:
    extract_document -> extract_positioned_terms -> resolve_locations_per_term
    -> DrawingOverlayRecord.
    """

    evidence_id: str
    inspection_run_id: str
    master_drawing_id: str
    file_path: str
    # The master drawing's own region index, used for Case B (reference
    # lookup, matched by inspection type + location) and to annotate
    # Case A (alignment) results.
    region_index: list[MasterRegion] = field(default_factory=list)
    # Result of a prior visual-registration attempt (this document against
    # the master), if one was run. None if not attempted or it failed.
    registration_transform: RegistrationTransform | None = None


@dataclass
class UnresolvedEvidenceRecord:
    """What gets returned for a piece of document evidence that could not
    be placed on the master drawing — reported explicitly so a human can
    fix the region index or retry registration, rather than the evidence
    silently vanishing.
    """

    evidence_id: str
    inspection_run_id: str
    master_drawing_id: str
    reason: str
    extracted_terms: list[PositionedTerm]

    def to_dict(self) -> dict:
        return {
            "evidenceId": self.evidence_id,
            "inspectionRunId": self.inspection_run_id,
            "masterDrawingId": self.master_drawing_id,
            "reason": self.reason,
            "extractedTerms": [t.to_dict() for t in self.extracted_terms],
        }


def _tags_from_positioned_terms(
    terms: list[PositionedTerm],
) -> NormalizedEvidenceTags:
    """Same bucketing as normalize_evidence_text(), but starting from
    already-extracted PositionedTerm instead of re-running extraction on
    a plain string. Keeps document and text paths sharing one tag shape.
    """
    bucket_terms = [pt.term for pt in terms if pt.term.category in _CATEGORY_TO_TAGS_FIELD]
    tags = NormalizedEvidenceTags(raw_terms=bucket_terms)
    for category, field_name in _CATEGORY_TO_TAGS_FIELD.items():
        canonicals = [
            pt.term.canonical for pt in terms if pt.term.category == category
        ]
        deduped = list(dict.fromkeys(canonicals))
        setattr(tags, field_name, deduped)
    tags.confidence_label = overall_confidence_label(bucket_terms)
    return tags


def _build_overlay_from_location_result(
    evidence: DocumentEvidenceInput,
    terms: list[PositionedTerm],
    result: LocationMatchResult,
    inspection_date: date | None,
    uploaded_at: datetime,
) -> DrawingOverlayRecord:
    """Build one overlay from the unified orchestrator result."""
    tags = _tags_from_positioned_terms(terms)
    severity = _severity_from_tags(tags)

    label = tags.inspection_types[0] if tags.inspection_types else "Inspection finding"
    if tags.locations:
        label = f"{label} — {tags.locations[0]}"

    region_id_str = str(result.region_id) if result.region_id is not None else None

    return DrawingOverlayRecord(
        id=f"overlay_{evidence.evidence_id}_{region_id_str or result.method.value}",
        drawing_id=evidence.master_drawing_id,
        inspection_run_id=evidence.inspection_run_id,
        bbox=result.bbox_fractional,
        label=label,
        severity=severity,
        tags=tags,
        inspection_date=inspection_date,
        uploaded_at=uploaded_at,
        region_id=region_id_str,
    )


def map_document_to_overlays(
    evidence: DocumentEvidenceInput,
    *,
    session: Session | None = None,
    page: int = 1,
) -> tuple[list[DrawingOverlayRecord], list[UnresolvedEvidenceRecord]]:
    """Full pipeline entry point for an uploaded document (PDF, scanned
    PDF, or photo): extract text, find vocabulary terms with positions,
    resolve each to a location on the master drawing, and produce overlay
    records.

    Returns (overlays, unresolved) rather than raising on partial
    failure: a single multi-page document can have some terms resolve and
    others not, and a caller (e.g. backend/api/routes/evidence.py) needs
    both lists to create overlays for what worked and flag what didn't,
    rather than losing the whole submission to one bad reference.
    """
    document: ExtractedDocument = extract_document(evidence.file_path)
    positioned_terms = extract_positioned_terms(
        document, categories=RESOLUTION_VOCAB_CATEGORIES
    )

    # Performed-on date from document text; upload moment shared by all
    # overlays produced from this single submission.
    inspection_date = extract_inspection_date(document)
    uploaded_at = datetime.now(timezone.utc)

    if session is not None and evidence.evidence_id.isdigit() and evidence.master_drawing_id.isdigit():
        result = resolve_evidence_location(
            session,
            evidence_id=int(evidence.evidence_id),
            master_drawing_id=int(evidence.master_drawing_id),
            page=page,
        )
        if result.method != ResolutionMethod.UNRESOLVED and result.bbox_fractional is not None:
            return [
                _build_overlay_from_location_result(
                    evidence,
                    positioned_terms,
                    result,
                    inspection_date,
                    uploaded_at,
                )
            ], []

        reason = result.notes or "Could not resolve a location on the master drawing."
        if not positioned_terms:
            reason = (
                "No controlled-vocabulary terms found in the document "
                "(extraction/OCR may have failed, or the document "
                "genuinely contains no recognizable inspection "
                "terminology)."
            )
        return [], [
            UnresolvedEvidenceRecord(
                evidence_id=evidence.evidence_id,
                inspection_run_id=evidence.inspection_run_id,
                master_drawing_id=evidence.master_drawing_id,
                reason=reason,
                extracted_terms=positioned_terms,
            )
        ]

    if not positioned_terms:
        return [], [
            UnresolvedEvidenceRecord(
                evidence_id=evidence.evidence_id,
                inspection_run_id=evidence.inspection_run_id,
                master_drawing_id=evidence.master_drawing_id,
                reason=(
                    "No controlled-vocabulary terms found in the document "
                    "(extraction/OCR may have failed, or the document "
                    "genuinely contains no recognizable inspection "
                    "terminology)."
                ),
                extracted_terms=[],
            )
        ]

    resolved_pairs = resolve_locations_per_term(
        document_terms=positioned_terms,
        master_drawing_id=evidence.master_drawing_id,
        region_index=evidence.region_index,
        registration_transform=evidence.registration_transform,
    )

    unresolved_terms: list[PositionedTerm] = []
    unresolved_reason: str | None = None
    resolved_terms: list[tuple[PositionedTerm, ResolvedLocation]] = []

    for term, resolved in resolved_pairs:
        if resolved.method == ResolutionMethod.UNRESOLVED or resolved.bbox_fractional is None:
            unresolved_terms.append(term)
            unresolved_reason = resolved.notes or unresolved_reason
        else:
            resolved_terms.append((term, resolved))

    unresolved: list[UnresolvedEvidenceRecord] = []
    if unresolved_terms:
        # One record for the whole document's unresolved terms, not one
        # per term — a failed reference lookup is a single finding-level
        # problem ("this document's location couldn't be placed"), not N
        # separate problems.
        unresolved.append(
            UnresolvedEvidenceRecord(
                evidence_id=evidence.evidence_id,
                inspection_run_id=evidence.inspection_run_id,
                master_drawing_id=evidence.master_drawing_id,
                reason=unresolved_reason or "Could not resolve a location.",
                extracted_terms=unresolved_terms,
            )
        )

    overlays: list[DrawingOverlayRecord] = []
    if resolved_terms:
        method = resolved_terms[0][1].method

        if method == ResolutionMethod.ALIGNMENT:
            # One photo/page = one piece of evidence = one overlay. Union
            # every resolved term's box into a single location, rather
            # than one overlay per recognized word.
            all_terms = [t for t, _ in resolved_terms]
            boxes = [r.bbox_fractional for _, r in resolved_terms if r.bbox_fractional]
            x0 = min(b[0] for b in boxes)
            y0 = min(b[1] for b in boxes)
            x1 = max(b[2] for b in boxes)
            y1 = max(b[3] for b in boxes)
            representative = next(
                (r for _, r in resolved_terms if r.matched_region),
                resolved_terms[0][1],
            )
            overlays.append(
                _build_overlay_record(
                    evidence,
                    all_terms,
                    (x0, y0, x1, y1),
                    representative,
                    inspection_date,
                    uploaded_at,
                )
            )
        else:
            # REFERENCE_LOOKUP: group by which master region each term
            # resolved to, so a document naming two different type+
            # location combinations produces two overlays.
            groups: dict[str | None, list[tuple[PositionedTerm, ResolvedLocation]]] = {}
            for term, resolved in resolved_terms:
                region_key = (
                    resolved.matched_region.region_id
                    if resolved.matched_region
                    else None
                )
                groups.setdefault(region_key, []).append((term, resolved))

            for region_key, group in groups.items():
                group_terms = [t for t, _ in group]
                representative = group[0][1]
                bbox = representative.bbox_fractional
                if bbox is None:
                    continue
                overlays.append(
                    _build_overlay_record(
                        evidence,
                        group_terms,
                        bbox,
                        representative,
                        inspection_date,
                        uploaded_at,
                    )
                )

    return overlays, unresolved


def _build_overlay_record(
    evidence: DocumentEvidenceInput,
    terms: list[PositionedTerm],
    bbox_fractional: tuple[float, float, float, float],
    representative: ResolvedLocation,
    inspection_date: date | None,
    uploaded_at: datetime,
) -> DrawingOverlayRecord:
    """Shared overlay-construction step used by both the alignment and
    reference-lookup branches of map_document_to_overlays, so label/
    severity logic lives in exactly one place.
    """
    tags = _tags_from_positioned_terms(terms)
    severity = _severity_from_tags(tags)

    label = tags.inspection_types[0] if tags.inspection_types else "Inspection finding"
    if representative.matched_region and representative.matched_region.location_labels:
        label = f"{label} — {representative.matched_region.location_labels[0]}"
    elif tags.locations:
        label = f"{label} — {tags.locations[0]}"

    matched_region_id: str | None = (
        representative.matched_region.region_id if representative.matched_region else None
    )

    return DrawingOverlayRecord(
        id=f"overlay_{evidence.evidence_id}_{matched_region_id or 'unmatched'}",
        drawing_id=representative.master_drawing_id,
        inspection_run_id=evidence.inspection_run_id,
        bbox=bbox_fractional,
        label=label,
        severity=severity,
        tags=tags,
        inspection_date=inspection_date,
        uploaded_at=uploaded_at,
        region_id=matched_region_id,
    )
