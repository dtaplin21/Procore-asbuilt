"""Load a run's drawing and write its overlays and findings.

run_inspection_mapping still decides the order. These helpers load the
master drawing, place overlays on regions, and create a finding when the
outcome needs one. A missing drawing returns an error dict and does not raise.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, cast

from sqlalchemy.orm import Session

from ai.pipelines.resolution_vocab import RESOLUTION_VOCAB_CATEGORIES
from ai.pipelines.term_extractor import ExtractedTerm, extract_terms, overall_confidence_label
from models.models import Drawing, DrawingRegion, EvidenceRecord, Finding, InspectionRun
from services.file_storage import get_file_path
from services.overlay_geometry import UNMAPPED_GEOMETRY
from services.storage import StorageService

FINDING_CONFIDENCE_THRESHOLD = 0.70


def should_create_finding(outcome: str, confidence: Optional[float]) -> bool:
    """Create a finding for fail, mixed, or a confidence below the threshold."""
    if outcome in ("fail", "mixed"):
        return True

    if confidence is not None and confidence < FINDING_CONFIDENCE_THRESHOLD:
        return True

    return False


def create_and_persist_finding(
    db: Session,
    ctx: Dict[str, Any],
) -> Optional[Finding]:
    """Create a Finding when the inspection outcome requires escalation."""
    run = ctx["run"]
    evidence = ctx.get("evidence")
    master_drawing = ctx["master_drawing"]
    inspection_result = ctx.get("inspection_result")

    if inspection_result is None:
        return None

    outcome = getattr(inspection_result, "outcome", "unknown") or "unknown"

    # Confidence is not extracted by the outcome model yet. Read it if a later step added it.
    confidence = ctx.get("confidence")

    if not should_create_finding(outcome, confidence):
        return None

    project_id = getattr(run, "project_id", None)
    if project_id is None:
        return None

    evidence_id = getattr(run, "evidence_id", None)
    del evidence_id
    master_drawing_id = cast(int, master_drawing.id)
    inspection_run_id = cast(int, run.id)
    notes = getattr(inspection_result, "notes", None)

    severity = "high" if outcome == "fail" else "medium"
    evidence_title = getattr(evidence, "title", None) if evidence else None
    drawing_name = getattr(master_drawing, "name", "drawing") or "drawing"
    title = f"Inspection failed: {evidence_title or drawing_name}"[:255]
    description = notes or f"Inspection result marked as {outcome}."
    affected_items = [f"Inspection run #{inspection_run_id}", f"Drawing #{master_drawing_id}"]

    storage = StorageService(db)
    finding = storage.create_finding(
        project_id=project_id,
        type="deviation",
        severity=severity,
        title=title,
        description=description,
        affected_items=affected_items,
        drawing_id=master_drawing_id,
        source="model",
    )
    return finding


def attach_finding_to_overlays(
    db: Session,
    overlays: List[Any],
    finding: Optional[Finding],
) -> None:
    """Store finding linkage in drawing_overlays.meta."""
    if not overlays:
        return

    for overlay in overlays:
        current_meta = getattr(overlay, "meta", None) or {}
        if not isinstance(current_meta, dict):
            current_meta = {}

        current_meta["finding_created"] = finding is not None
        if finding is not None:
            current_meta["finding_id"] = getattr(finding, "id", None)

        overlay.meta = current_meta

    db.flush()


def load_evidence_and_master(
    db: Session,
    run: InspectionRun,
) -> Dict[str, Any]:
    """Load the run's evidence and master drawing, and resolve file paths.

    Returns a dict with run, evidence, master_drawing, evidence_path,
    master_drawing_path, and error. error is set when the drawing is missing
    or a storage key cannot be resolved.
    """
    master_drawing_id = cast(int, run.master_drawing_id)
    evidence_id = getattr(run, "evidence_id", None)

    master_drawing = db.query(Drawing).filter(Drawing.id == master_drawing_id).first()
    if master_drawing is None:
        return {"run": run, "error": "Master drawing not found"}

    evidence: Optional[EvidenceRecord] = None
    if evidence_id is not None:
        evidence = db.query(EvidenceRecord).filter(EvidenceRecord.id == evidence_id).first()

    evidence_path: Optional[Path] = None
    master_drawing_path: Optional[Path] = None

    if evidence is not None:
        evidence_key = getattr(evidence, "storage_key", None)
        if evidence_key:
            try:
                evidence_path = get_file_path(evidence_key)
            except Exception as e:
                return {
                    "run": run,
                    "evidence": evidence,
                    "master_drawing": master_drawing,
                    "error": f"Failed to resolve evidence file path: {e}",
                }

    master_key = getattr(master_drawing, "storage_key", None)
    if master_key:
        try:
            master_drawing_path = get_file_path(master_key)
        except Exception as e:
            return {
                "run": run,
                "evidence": evidence,
                "master_drawing": master_drawing,
                "evidence_path": evidence_path,
                "error": f"Failed to resolve master drawing file path: {e}",
            }

    return {
        "run": run,
        "evidence": evidence,
        "master_drawing": master_drawing,
        "evidence_path": evidence_path,
        "master_drawing_path": master_drawing_path,
        "error": None,
    }


def extract_vocabulary_tags(ctx: Dict[str, Any]) -> list[ExtractedTerm]:
    """Parse evidence text_content for canonical inspection vocabulary."""
    evidence = ctx.get("evidence")
    if evidence is None:
        return []

    text = getattr(evidence, "text_content", None) or ""
    if not str(text).strip():
        return []

    return extract_terms(str(text), categories=RESOLUTION_VOCAB_CATEGORIES)


def vocabulary_meta(terms: list[ExtractedTerm]) -> Dict[str, Any]:
    """Serialize extracted terms for overlay meta."""
    if not terms:
        return {}
    return {
        "vocabulary_terms": [t.to_dict() for t in terms],
        "vocabulary_confidence": overall_confidence_label(terms),
    }


def resolve_region_geometries(
    db: Session,
    master_drawing_id: int,
    evidence: Optional[EvidenceRecord],
) -> List[tuple[Dict[str, Any], Dict[str, Any]]]:
    """Resolve overlay geometries from drawing_regions via evidence metadata.

    Evidence meta may contain region_id, region_ids, or region_label.
    When nothing matches, the geometry is the unmapped sheet and meta
    includes unmapped=True.
    """
    meta: Dict[str, Any] = {}
    regions = (
        db.query(DrawingRegion)
        .filter(DrawingRegion.master_drawing_id == master_drawing_id)
        .all()
    )
    region_by_id = {cast(int, r.id): r for r in regions}
    region_by_label = {(getattr(r, "label", "") or "").strip().lower(): r for r in regions}
    out: List[tuple[Dict[str, Any], Dict[str, Any]]] = []

    if evidence is not None:
        ev_meta = getattr(evidence, "meta", None) or {}
        if not isinstance(ev_meta, dict):
            ev_meta = {}

        region_ids = ev_meta.get("region_ids")
        if isinstance(region_ids, list):
            for rid in region_ids:
                if rid in region_by_id:
                    reg = region_by_id[rid]
                    geom = reg.geometry
                    if isinstance(geom, dict):
                        out.append((dict(geom), dict(meta)))

        if not out:
            region_id = ev_meta.get("region_id")
            if region_id is not None and region_id in region_by_id:
                reg = region_by_id[region_id]
                geom = reg.geometry
                if isinstance(geom, dict):
                    out.append((dict(geom), dict(meta)))

        if not out:
            region_label = ev_meta.get("region_label")
            if region_label is not None:
                label_norm = str(region_label).strip().lower()
                if label_norm in region_by_label:
                    reg = region_by_label[label_norm]
                    geom = reg.geometry
                    if isinstance(geom, dict):
                        out.append((dict(geom), dict(meta)))

    if not out:
        meta["unmapped"] = True
        out.append((dict(UNMAPPED_GEOMETRY), meta))

    return out


def map_and_persist_overlays(
    db: Session,
    ctx: Dict[str, Any],
) -> List[Any]:
    """Persist one overlay per resolved region, or one unmapped overlay."""
    run = ctx["run"]
    master_drawing = ctx["master_drawing"]
    evidence = ctx.get("evidence")
    inspection_result = ctx.get("inspection_result")

    master_drawing_id = cast(int, master_drawing.id)
    run_id = cast(int, run.id)

    status = (
        getattr(inspection_result, "outcome", "unknown")
        if inspection_result is not None
        else "unknown"
    )
    if status not in ("pass", "fail", "unknown"):
        status = "unknown"

    vocabulary_terms = ctx.get("vocabulary_terms") or []
    vocab_meta = vocabulary_meta(vocabulary_terms)

    geometries_and_meta = resolve_region_geometries(db, master_drawing_id, evidence)
    storage = StorageService(db)
    overlays: List[Any] = []
    for geometry, meta in geometries_and_meta:
        if vocab_meta:
            meta = {**meta, **vocab_meta}
        overlay = storage.create_drawing_overlay(
            master_drawing_id,
            geometry,
            status,
            meta=meta or None,
            inspection_run_id=run_id,
        )
        overlays.append(overlay)
    return overlays
