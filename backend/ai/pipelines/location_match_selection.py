"""Choose a location among match candidates.

The orchestrator still loads drawings and builds candidates. This module
holds the candidate records, the sheet-number filter, and the tie-break
that picks one winner. Callers can keep importing those names from
location_match_orchestrator.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

from ai.pipelines.candidate_tile_selector import CandidateTile
from ai.pipelines.drawing_location_resolver import MasterRegion, ResolutionMethod
from ai.pipelines.fractional_coords import bbox_intersects_page
from models.document_clue import DocumentClue
from services.inspection_match_persistence import MatchStatus


SCORE_TIE_EPSILON = 0.01

METHOD_TIEBREAK_PRIORITY: tuple[ResolutionMethod, ...] = (
    ResolutionMethod.COORDINATE_LOOKUP,
    ResolutionMethod.STATION_LOOKUP,
    ResolutionMethod.REFERENCE_LOOKUP,
    ResolutionMethod.ALIGNMENT,
    ResolutionMethod.CONTOUR_MATCH,
)

_SHEET_REF_TOKEN_RE = re.compile(
    r"^(?:[A-Z]{1,3}-?\d{2,4}[A-Z]?|[A-Z]\d+\.[A-Z]\d+\.\d{2,4}|[A-Z]\d+\.\d{2,4})$",
    re.IGNORECASE,
)

@dataclass(frozen=True)
class MethodCandidate:
    method: ResolutionMethod
    confidence: float
    bbox_fractional: tuple[float, float, float, float] | None
    page: int = 1
    region_id: int | None = None
    source_drawing_id: int | None = None
    notes: str = ""


@dataclass(frozen=True)
class LocationMatchCandidate:
    method: ResolutionMethod
    confidence: float
    bbox_fractional: tuple[float, float, float, float] | None
    page: int
    region_id: int | None = None
    source_drawing_id: int | None = None
    supporting_clues: tuple[str, ...] = ()
    contradicting_signals: tuple[str, ...] = ()
    notes: str = ""


@dataclass(frozen=True)
class LocationMatchResult:
    master_drawing_id: int
    method: ResolutionMethod
    confidence: float
    bbox_fractional: tuple[float, float, float, float] | None
    page: int
    region_id: int | None = None
    notes: str = ""

    @classmethod
    def unresolved(
        cls,
        master_drawing_id: int,
        *,
        notes: str = "No location match found.",
    ) -> LocationMatchResult:
        return cls(
            master_drawing_id=master_drawing_id,
            method=ResolutionMethod.UNRESOLVED,
            confidence=0.0,
            bbox_fractional=None,
            page=1,
            region_id=None,
            notes=notes,
        )

    @classmethod
    def from_candidate(
        cls,
        master_drawing_id: int,
        candidate: MethodCandidate | LocationMatchCandidate,
    ) -> LocationMatchResult:
        return cls(
            master_drawing_id=master_drawing_id,
            method=candidate.method,
            confidence=candidate.confidence,
            bbox_fractional=candidate.bbox_fractional,
            page=candidate.page,
            region_id=candidate.region_id,
            notes=candidate.notes,
        )


def method_candidate_from_location(
    candidate: LocationMatchCandidate,
) -> MethodCandidate:
    return MethodCandidate(
        method=candidate.method,
        confidence=candidate.confidence,
        bbox_fractional=candidate.bbox_fractional,
        page=candidate.page,
        region_id=candidate.region_id,
        source_drawing_id=candidate.source_drawing_id,
        notes=candidate.notes,
    )


def _is_sheet_ref_token(value: str) -> bool:
    cleaned = value.strip().upper().replace(" ", "")
    if not cleaned:
        return False
    return bool(_SHEET_REF_TOKEN_RE.match(cleaned))


def _clue_display_value(clue: DocumentClue) -> str:
    return str(getattr(clue, "clue_value", None) or getattr(clue, "value", "") or "").strip()


def _non_sheet_supporting_clues(clues: Sequence[str]) -> tuple[str, ...]:
    return tuple(
        clue
        for clue in clues
        if not _is_sheet_ref_token(clue.split(":", 1)[-1])
    )


def _filter_off_page_candidates(
    candidates: Sequence[LocationMatchCandidate],
) -> list[LocationMatchCandidate]:
    """Drop candidates whose bbox does not overlap the drawable page."""
    kept: list[LocationMatchCandidate] = []
    for candidate in candidates:
        bbox = candidate.bbox_fractional
        if bbox is None or bbox_intersects_page(bbox):
            kept.append(candidate)
    return kept


def _filter_sheet_only_candidates(
    candidates: Sequence[LocationMatchCandidate],
) -> list[LocationMatchCandidate]:
    """Drop candidates whose only supporting signals are sheet-number tokens."""
    kept: list[LocationMatchCandidate] = []
    for candidate in candidates:
        if not candidate.supporting_clues:
            kept.append(candidate)
            continue
        if _non_sheet_supporting_clues(candidate.supporting_clues):
            kept.append(candidate)
    return kept


def _region_clue_hits(
    region: MasterRegion,
    clues: Sequence[DocumentClue],
) -> tuple[str, ...]:
    location_labels = {label.lower() for label in region.location_labels}
    inspection_types = {tag.lower() for tag in region.inspection_types}
    hits: list[str] = []
    for clue in clues:
        if getattr(clue, "location_relevant", True) is False:
            continue
        value = _clue_display_value(clue)
        if not value or _is_sheet_ref_token(value):
            continue
        lower = value.lower()
        if any(lower in label or label in lower for label in location_labels):
            hits.append(f"location:{value}")
        if any(lower in tag or tag in lower for tag in inspection_types):
            hits.append(f"inspection_type:{value}")
    return tuple(dict.fromkeys(hits))

def _clue_hits_for_tile(
    tile: CandidateTile,
    clues: Sequence[DocumentClue],
) -> tuple[str, ...]:
    haystack = tile.text.upper()
    hits: list[str] = []
    for clue in clues:
        value = _clue_display_value(clue)
        if not value or _is_sheet_ref_token(value):
            continue
        if value.upper() in haystack:
            hits.append(f"clue:{value}")
    return tuple(dict.fromkeys(hits))

def _method_priority(method: ResolutionMethod) -> int:
    try:
        return METHOD_TIEBREAK_PRIORITY.index(method)
    except ValueError:
        return len(METHOD_TIEBREAK_PRIORITY)


def select_best_location_match(
    candidates: Sequence[MethodCandidate],
) -> MethodCandidate | None:
    """Pick the highest-confidence candidate; tie-break by method priority within epsilon."""
    actionable = [
        candidate
        for candidate in candidates
        if candidate.confidence > 0 and candidate.bbox_fractional is not None
    ]
    if not actionable:
        return None

    best_confidence = max(candidate.confidence for candidate in actionable)
    tied = [
        candidate
        for candidate in actionable
        if candidate.confidence >= best_confidence - SCORE_TIE_EPSILON
    ]
    return min(
        tied,
        key=lambda candidate: (_method_priority(candidate.method), -candidate.confidence),
    )


def match_status_from_result(result: LocationMatchResult) -> MatchStatus:
    if result.method == ResolutionMethod.UNRESOLVED:
        return "no_match"
    return "matched"

