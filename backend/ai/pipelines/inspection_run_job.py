"""Run one inspection mapping job from queued through complete or failed.

Routes still call run_inspection_mapping, which inspection_mapping re-exports.
This module classifies the run, saves the outcome, writes overlays and a
finding, and updates the run status. A failure while marking the run failed
is logged and does not raise.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional, cast

from sqlalchemy.orm import Session

from ai.pipelines.inspection_run_classification import (
    KNOWN_INSPECTION_TYPES,
    OUTCOMES,
    classify_inspection_type_llm as _classify_inspection_type_llm,
    extract_outcomes_llm as _extract_outcomes_llm,
    lookup_inspection_type_from_evidence as _lookup_inspection_type_from_evidence,
)
from ai.pipelines.inspection_run_persistence import (
    attach_finding_to_overlays as _attach_finding_to_overlays,
    create_and_persist_finding as _create_and_persist_finding,
    extract_vocabulary_tags as _extract_vocabulary_tags,
    load_evidence_and_master as _load_evidence_and_master,
    map_and_persist_overlays as _map_and_persist_overlays,
)
from errors import stored_failure
from models.models import InspectionRun
from services.storage import StorageService

logger = logging.getLogger(__name__)


def _classify_and_persist_inspection_type(
    db: Session,
    ctx: Dict[str, Any],
) -> str:
    """Classify the inspection type and store it on the run.

    An existing type on the run is kept when it matches a known type.
    Otherwise the type comes from the evidence trade or spec section, then
    from the model. No evidence means unknown.
    """
    run = ctx["run"]
    evidence = ctx.get("evidence")

    existing = getattr(run, "inspection_type", None)
    if existing and str(existing).strip():
        inspection_type = str(existing).strip().lower()
        for known in KNOWN_INSPECTION_TYPES:
            if known == inspection_type or known in inspection_type:
                inspection_type = known
                break
    elif evidence is not None:
        inspection_type = _lookup_inspection_type_from_evidence(evidence)
        if inspection_type is None:
            title = getattr(evidence, "title", "") or ""
            trade = getattr(evidence, "trade", None)
            spec = getattr(evidence, "spec_section", None)
            text = getattr(evidence, "text_content", None)
            inspection_type = _classify_inspection_type_llm(title, trade, spec, text)
    else:
        inspection_type = "unknown"

    storage = StorageService(db)
    run_id = cast(int, run.id)
    storage.update_inspection_run_status(run_id, run.status, inspection_type=inspection_type)
    return inspection_type


def _extract_and_persist_outcomes(
    db: Session,
    ctx: Dict[str, Any],
) -> Optional[Any]:
    """Read the outcome from evidence and store an inspection result.

    No linked evidence is stored as unknown with a fixed note. An outcome
    outside pass, fail, mixed, and unknown is stored as unknown.
    """
    run = ctx["run"]
    evidence = ctx.get("evidence")
    inspection_type = ctx.get("inspection_type", "unknown")

    if evidence is not None:
        title = getattr(evidence, "title", "") or ""
        text = getattr(evidence, "text_content", None)
        outcome, notes = _extract_outcomes_llm(title, inspection_type, text)
    else:
        outcome = "unknown"
        notes = "No evidence document linked"

    outcome = outcome if outcome in OUTCOMES else "unknown"

    storage = StorageService(db)
    run_id = cast(int, run.id)
    result = storage.create_inspection_result(
        run_id, outcome, notes=notes or None, source="model"
    )
    return result


def run_inspection_mapping(db: Session, run: InspectionRun) -> Dict[str, Any]:
    """Load, classify, and write one inspection run.

    The run moves to processing, then to complete. A load error or an
    unexpected failure marks the run failed and returns an error string.
    The returned dict includes the loaded records, the inspection type,
    the result, overlays, and the finding when one was created.
    """
    storage = StorageService(db)
    run_id = cast(int, run.id)
    now = datetime.now(timezone.utc)

    def _mark_failed(err: str) -> None:
        """Update run status to failed. Must not raise so the request does not crash."""
        try:
            storage.update_inspection_run_status(
                run_id,
                "failed",
                completed_at=datetime.now(timezone.utc),
                error_message=stored_failure("INSPECTION_PLACEMENT_FAILED", err),
            )
        except Exception:
            from observability.side_effects import log_side_effect_failed

            log_side_effect_failed(
                logger,
                "INSPECTION_MAPPING_STATUS_UPDATE_FAILED",
                run_id=run_id,
            )

    try:
        storage.update_inspection_run_status(
            run_id,
            "processing",
            started_at=now,
        )

        ctx = _load_evidence_and_master(db, run)
        if ctx.get("error"):
            _mark_failed(ctx["error"])
            return ctx

        inspection_type = _classify_and_persist_inspection_type(db, ctx)
        ctx["inspection_type"] = inspection_type

        result = _extract_and_persist_outcomes(db, ctx)
        ctx["inspection_result"] = result

        vocabulary_terms = _extract_vocabulary_tags(ctx)
        ctx["vocabulary_terms"] = vocabulary_terms
        if vocabulary_terms:
            ctx["confidence"] = min(t.confidence_score for t in vocabulary_terms)

        overlays = _map_and_persist_overlays(db, ctx)
        ctx["drawing_overlays"] = overlays

        finding = _create_and_persist_finding(db, ctx)
        ctx["finding"] = finding

        _attach_finding_to_overlays(db, overlays, finding)

        storage.update_inspection_run_status(
            run_id,
            "complete",
            completed_at=datetime.now(timezone.utc),
        )

        return ctx

    except Exception:
        logger.exception(
            "inspection_mapping_pipeline_failed",
            extra={"run_id": run_id},
        )
        _mark_failed("Inspection processing failed")
        return {"run": run, "error": "Inspection processing failed"}
