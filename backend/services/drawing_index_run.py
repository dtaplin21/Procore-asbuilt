"""Run a drawing index.

Clears the previous auto-index, runs OCR and region building, digitizes
pages, and records the index status. The job queue stays in
drawing_index_jobs. Callers can keep importing these functions from there.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, cast

from sqlalchemy.orm import Session

from ai.pipelines.master_drawing_indexer import IndexResult, index_master_drawing
from ai.pipelines.master_drawing_region_builder import AUTO_INDEX_REGION_SOURCE
from config import settings
from models.drawing_landmark import DrawingLandmark
from models.drawing_region import DrawingRegion
from models.drawing_survey_point import DrawingSurveyPoint
from models.drawing_text_element import DrawingTextElement
from models.models import Drawing, DrawingRendition
from services.drawing_scale_promotion import apply_viewport_scale_promotion
from services.inspection_matching_jobs import (
    enqueue_rematch_after_master_reindex,
    flush_deferred_inspection_matches_for_drawing,
    flush_inspection_matches_for_linked_auxiliary_drawing,
)
from services.storage import open_storage_path
from services.viewport_seeding import maybe_seed_viewports_after_index

logger = logging.getLogger(__name__)


_LINKED_DRAWING_SOURCE = "linked_evidence"
_INSPECTION_EVIDENCE_SOURCE = "inspection_evidence"
INSPECTION_INDEXABLE_SOURCES = frozenset(
    {_LINKED_DRAWING_SOURCE, _INSPECTION_EVIDENCE_SOURCE}
)
INDEX_STATUS_PENDING_DOCUMENT_AI = "pending_document_ai"


def set_document_ai_pending(
    session: Session,
    drawing: Drawing,
    pending: dict[str, object],
) -> None:
    """Record in-flight Document AI batch metadata on the drawing row."""
    drawing.index_status = INDEX_STATUS_PENDING_DOCUMENT_AI  # type: ignore[assignment]
    existing = cast(dict[str, Any] | None, drawing.index_stats_json)
    stats: dict[str, Any] = dict(existing) if isinstance(existing, dict) else {}
    stats["document_ai_pending"] = pending
    drawing.index_stats_json = stats  # type: ignore[assignment]
    session.flush()


def clear_document_ai_pending(drawing: Drawing) -> None:
    existing = cast(dict[str, Any] | None, drawing.index_stats_json)
    if not isinstance(existing, dict):
        return
    stats: dict[str, Any] = dict(existing)
    stats.pop("document_ai_pending", None)
    drawing.index_stats_json = stats  # type: ignore[assignment]


def region_geometry_source(geometry: object) -> str | None:
    if not isinstance(geometry, dict):
        return None
    meta = geometry.get("meta")
    if not isinstance(meta, dict):
        return None
    source = meta.get("source")
    return str(source) if source is not None else None


def is_auto_index_region(region: DrawingRegion) -> bool:
    return region_geometry_source(region.geometry) == AUTO_INDEX_REGION_SOURCE

def clear_drawing_index_artifacts(session: Session, drawing_id: int) -> None:
    """Remove indexed text elements and auto-generated regions before re-index."""
    drawing = session.get(Drawing, drawing_id)
    if drawing is not None:
        # Re-derive scale from title-block parse + viewport promotion each run.
        drawing.scale_json = None  # type: ignore[assignment]

    session.query(DrawingTextElement).filter(
        DrawingTextElement.master_drawing_id == drawing_id
    ).delete(synchronize_session=False)

    session.query(DrawingSurveyPoint).filter(
        DrawingSurveyPoint.drawing_id == drawing_id,
        DrawingSurveyPoint.source == "auto_index",
    ).delete(synchronize_session=False)

    session.query(DrawingLandmark).filter(
        DrawingLandmark.drawing_id == drawing_id,
        DrawingLandmark.source == "auto_index",
    ).delete(synchronize_session=False)

    auto_regions = [
        region
        for region in session.query(DrawingRegion)
        .filter(DrawingRegion.master_drawing_id == drawing_id)
        .all()
        if is_auto_index_region(region)
    ]
    for region in auto_regions:
        session.delete(region)


def ensure_linked_attachment_ready_for_index(session: Session, drawing: Drawing) -> bool:
    """Mark linked attachment drawings ready for OCR when the PDF is already on disk."""
    if cast(str, drawing.processing_status) == "ready":
        return True

    storage_key = cast(str | None, drawing.storage_key)
    if not storage_key:
        return False

    source_path = open_storage_path(storage_key)
    if not source_path.exists():
        return False

    drawing.processing_status = "ready"  # type: ignore[assignment]
    session.flush()
    return True


def index_inspection_attachment_drawing_sync(
    session: Session,
    drawing_id: int,
    *,
    force: bool = False,
) -> IndexResult | None:
    """Run ``index_master_drawing`` synchronously for inspection / linked attachment PDFs."""
    if not settings.drawing_index_enabled:
        return None

    drawing = session.get(Drawing, drawing_id)
    if drawing is None:
        return None
    if cast(str | None, drawing.source) not in INSPECTION_INDEXABLE_SOURCES:
        return None
    if not force and cast(str, drawing.index_status) == "ready":
        return None

    if not ensure_linked_attachment_ready_for_index(session, drawing):
        logger.warning(
            "linked_attachment_sync_index_not_ready",
            extra={"drawing_id": drawing_id},
        )
        return None

    drawing.index_status = "processing"  # type: ignore[assignment]
    drawing.index_error = None  # type: ignore[assignment]
    session.flush()

    try:
        clear_drawing_index_artifacts(session, drawing_id)
        result = index_master_drawing(drawing_id, session)
        _apply_index_result(drawing, result)
        session.flush()
        maybe_seed_viewports_after_index(session, drawing_id)
        maybe_digitize_drawing_after_index(session, drawing_id)
        apply_viewport_scale_promotion(session, drawing)
        stays_ready = apply_stage_checks_after_digitize(session, drawing)
        session.commit()
        if stays_ready:
            flush_inspection_matches_for_linked_auxiliary_drawing(session, drawing_id)
        return result if stays_ready else None
    except Exception as exc:
        drawing.index_status = "failed"  # type: ignore[assignment]
        drawing.index_error = str(exc)  # type: ignore[assignment]
        session.flush()
        logger.exception(
            "linked_attachment_sync_index_failed",
            extra={"drawing_id": drawing_id},
        )
        return None


def index_linked_attachment_drawing_sync(
    session: Session,
    drawing_id: int,
) -> IndexResult | None:
    """Backward-compatible alias for linked attachment sync index."""
    return index_inspection_attachment_drawing_sync(session, drawing_id)


def index_linked_attachment_drawings_sync(
    session: Session,
    drawing_ids: list[int],
) -> list[int]:
    """OCR-index every linked attachment; return ids that reached index_status=ready."""
    indexed: list[int] = []
    for drawing_id in drawing_ids:
        result = index_inspection_attachment_drawing_sync(session, drawing_id)
        if result is not None:
            indexed.append(drawing_id)
    return indexed


def apply_stage_checks_after_digitize(session: Session, drawing: Drawing) -> bool:
    """Record CAPTURE and GROUNDING on the index. A dropped chain means the index is not ready.

    Returns True when the drawing can stay ``ready``.
    """
    stats_raw = drawing.index_stats_json
    stats: dict[str, Any] = dict(stats_raw) if isinstance(stats_raw, dict) else {}
    graphs = stats.get("sheetEntityGraph")
    capture_failed: list[str] = []
    grounding_pages: list[str] = []
    if isinstance(graphs, dict):
        for page, graph in graphs.items():
            if not isinstance(graph, dict):
                continue
            meta = graph.get("meta") if isinstance(graph.get("meta"), dict) else {}
            capture = meta.get("capture_check") if isinstance(meta.get("capture_check"), dict) else {}
            if capture.get("outcome") == "FAILED":
                capture_failed.append(f"page {page}: dropped {capture.get('dropped')}")
            grounding = meta.get("grounding_check") if isinstance(meta.get("grounding_check"), dict) else {}
            if grounding.get("outcome") == "WARN":
                grounding_pages.append(str(page))
    frame = stats.get("frame_check") if isinstance(stats.get("frame_check"), dict) else {}
    stats["stageChecks"] = {
        "CAPTURE": {
            "outcome": "FAILED" if capture_failed else "OK",
            "reason": "CHAIN_CAP" if capture_failed else "KEPT",
            "detail": capture_failed,
        },
        "GROUNDING": {
            "outcome": "WARN" if grounding_pages else "OK",
            "reason": "EMPTY_OUTPUT" if grounding_pages else "HAS_SYMBOLS",
            "pages": grounding_pages,
        },
        "FRAME": frame or {"outcome": "INSUFFICIENT", "reason": "NO_FRAME_REPORT"},
    }
    drawing.index_stats_json = stats  # type: ignore[assignment]
    if capture_failed:
        drawing.index_status = "failed"  # type: ignore[assignment]
        drawing.index_error = ("CAPTURE CHAIN_CAP " + "; ".join(capture_failed))[:500]  # type: ignore[assignment]
        session.flush()
        return False
    session.flush()
    return True


def _apply_index_result(drawing: Drawing, result: IndexResult) -> None:
    drawing.index_status = "ready"  # type: ignore[assignment]
    drawing.index_error = None  # type: ignore[assignment]
    drawing.indexed_at = datetime.now(timezone.utc)  # type: ignore[assignment]
    stats = result.to_stats_json()
    drawing.index_stats_json = stats  # type: ignore[assignment]
    clear_document_ai_pending(drawing)
    if result.scale_json is not None:
        drawing.scale_json = result.scale_json  # type: ignore[assignment]
    if result.page_meta_json is not None:
        drawing.page_meta_json = result.page_meta_json  # type: ignore[assignment]


def _rendition_png_for_page(session: Session, drawing_id: int, page: int) -> Path | None:
    """Return absolute Path to a ready page PNG, or None."""
    rendition = (
        session.query(DrawingRendition)
        .filter(
            DrawingRendition.drawing_id == int(drawing_id),
            DrawingRendition.page_number == int(page),
            DrawingRendition.render_status == "ready",
        )
        .one_or_none()
    )
    if rendition is None:
        return None
    key = cast(str | None, rendition.image_storage_key)
    if not key:
        return None
    path = open_storage_path(key)
    return path if path.exists() else None


def maybe_digitize_drawing_after_index(session: Session, drawing_id: int) -> None:
    """Optionally digitize pages after OCR index (non-blocking for the index job).

    Controlled by ``SHEET_DIGITIZATION_ENABLED`` (default true). Failures are
    logged and never raised to the caller — missing YOLO weights must not fail index.
    """
    if not settings.sheet_digitization_enabled:
        return

    from services.sheet_digitization import digitize_drawing_page

    try:
        renditions = (
            session.query(DrawingRendition)
            .filter(
                DrawingRendition.drawing_id == int(drawing_id),
                DrawingRendition.render_status == "ready",
            )
            .order_by(DrawingRendition.page_number.asc())
            .all()
        )
        pages = [cast(int, r.page_number) for r in renditions] or [1]

        for page in pages:
            png_path = _rendition_png_for_page(session, drawing_id, page)
            if png_path is None:
                logger.info(
                    "sheet_digitization_skipped_no_rendition",
                    extra={"drawing_id": drawing_id, "page": page},
                )
                continue
            graph = digitize_drawing_page(
                session,
                int(drawing_id),
                page=int(page),
                rendition_png=png_path,
                persist=True,
            )
            logger.info(
                "sheet_digitization_complete",
                extra={
                    "drawing_id": drawing_id,
                    "page": page,
                    "viewports": len(graph.viewports),
                    "labels": len(graph.labels),
                    "symbols": len(graph.symbols),
                    "lines": len(graph.lines),
                    "associations": len(graph.associations),
                    "viewport_warning": bool(graph.meta.get("viewport_warning")),
                },
            )
        session.flush()
    except Exception:
        logger.exception(
            "sheet_digitization_failed",
            extra={"drawing_id": drawing_id},
        )
        # Do not session.rollback() — viewports are committed per-page before
        # digitization runs; rolling back here would discard flushed graph rows
        # in the caller's transaction while leaving committed viewports intact.


def run_drawing_index_job(drawing_id: int, session: Session) -> IndexResult:
    """Index a master drawing: clear prior auto-index data, run pipeline, persist status."""
    drawing = session.get(Drawing, drawing_id)
    if drawing is None:
        raise ValueError(f"Drawing {drawing_id} not found")

    if not settings.drawing_index_enabled:
        logger.info(
            "drawing_index_skipped_disabled",
            extra={"drawing_id": drawing_id},
        )
        return IndexResult()

    if cast(str, drawing.processing_status) != "ready":
        raise ValueError(
            f"Drawing {drawing_id} is not ready for index "
            f"(processing_status={drawing.processing_status})"
        )

    drawing.index_status = "processing"  # type: ignore[assignment]
    drawing.index_error = None  # type: ignore[assignment]
    session.commit()

    try:
        clear_drawing_index_artifacts(session, drawing_id)
        session.commit()

        result = index_master_drawing(drawing_id, session)
        _apply_index_result(drawing, result)
        session.commit()
        maybe_seed_viewports_after_index(session, drawing_id)
        maybe_digitize_drawing_after_index(session, drawing_id)
        apply_viewport_scale_promotion(session, drawing)
        stays_ready = apply_stage_checks_after_digitize(session, drawing)
        session.commit()
        if stays_ready:
            flush_deferred_inspection_matches_for_drawing(session, drawing_id)
            enqueue_rematch_after_master_reindex(session, drawing_id)
            flush_inspection_matches_for_linked_auxiliary_drawing(session, drawing_id)
        return result
    except Exception as exc:
        drawing.index_status = "failed"  # type: ignore[assignment]
        drawing.index_error = str(exc)  # type: ignore[assignment]
        session.commit()
        raise


async def process_drawing_index_job(drawing_id: int) -> None:
    """Async wrapper for run_drawing_index_job (CPU-bound work in a thread)."""
    from database import SessionLocal

    def _run() -> None:
        db = SessionLocal()
        try:
            run_drawing_index_job(drawing_id, db)
        finally:
            db.close()

    await asyncio.to_thread(_run)
