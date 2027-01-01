"""Hard-delete a drawing and the rows and files that belong only to it.

StorageService still exposes the same methods. The database delete commits
before local files are removed, so a file-cleanup failure cannot roll back
the row that is already gone.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Set, Tuple, cast

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from models.drawing_markup import DrawingMarkup
from models.drawing_overlay import DrawingOverlay
from models.drawing_region import DrawingRegion
from models.models import EvidenceDrawingLink, Finding, JobQueue

logger = logging.getLogger(__name__)


def _errors():
    import errors

    return errors


@dataclass(frozen=True)
class DrawingDeletionImpact:
    """Row counts for UI confirmation / audit before hard-deleting a drawing."""

    alignments_count: int
    diffs_count: int
    regions_count: int
    overlays_count: int
    findings_with_drawing_count: int
    evidence_links_count: int


def drawing_deletion_impact_counts(
    db: Session, project_id: int, drawing_id: int
) -> DrawingDeletionImpact:
    regions_count = (
        db.query(DrawingRegion)
        .filter(DrawingRegion.master_drawing_id == drawing_id)
        .count()
    )
    overlays_count = (
        db.query(DrawingOverlay)
        .filter(DrawingOverlay.master_drawing_id == drawing_id)
        .count()
    )
    findings_with_drawing_count = (
        db.query(Finding)
        .filter(
            Finding.project_id == project_id,
            Finding.drawing_id == drawing_id,
        )
        .count()
    )
    evidence_links_count = (
        db.query(EvidenceDrawingLink)
        .filter(
            EvidenceDrawingLink.project_id == project_id,
            EvidenceDrawingLink.drawing_id == drawing_id,
        )
        .count()
    )
    return DrawingDeletionImpact(
        alignments_count=0,
        diffs_count=0,
        regions_count=regions_count,
        overlays_count=overlays_count,
        findings_with_drawing_count=findings_with_drawing_count,
        evidence_links_count=evidence_links_count,
    )


def get_drawing_deletion_impact(
    db: Session, project_id: int, drawing_id: int
) -> DrawingDeletionImpact:
    from services.drawing_store import get_drawing

    if get_drawing(db, project_id, drawing_id) is None:
        raise _errors().DrawingNotFound(
            "Drawing not found",
            details={"drawing_id": drawing_id, "project_id": project_id},
        )
    return drawing_deletion_impact_counts(db, project_id, drawing_id)


def paths_under_upload_root_for_keys(*storage_keys: Optional[str]) -> List[Path]:
    """Resolve storage keys to absolute paths only when they stay under UPLOAD_ROOT."""
    from services.storage import UPLOAD_ROOT, storage_key_to_abs_path

    root = UPLOAD_ROOT.resolve()
    out: List[Path] = []
    for key in storage_keys:
        if not key:
            continue
        try:
            path = storage_key_to_abs_path(key).resolve()
        except OSError:
            continue
        try:
            path.relative_to(root)
        except ValueError:
            continue
        out.append(path)
    return out


@dataclass(frozen=True)
class DrawingFileCleanup:
    """Local paths and remote keys to remove after the drawing row is gone."""

    paths: Tuple[Path, ...]
    remote_keys: Tuple[str, ...]


def delete_drawing_record(
    db: Session, project_id: int, drawing_id: int
) -> DrawingFileCleanup:
    """Remove the drawing row and related records. File cleanup is returned separately."""
    from services.drawing_store import get_drawing, list_drawing_renditions

    drawing = get_drawing(db, project_id, drawing_id)
    if drawing is None:
        raise _errors().DrawingNotFound(
            "Drawing not found",
            details={"drawing_id": drawing_id, "project_id": project_id},
        )

    impact = drawing_deletion_impact_counts(db, project_id, drawing_id)
    logger.debug(
        "delete_drawing_hard impact drawing_id=%s project_id=%s %s",
        drawing_id,
        project_id,
        impact,
    )

    paths: List[Path] = []
    remote_keys: List[str] = []
    storage_key = cast(Optional[str], drawing.storage_key)
    if storage_key:
        remote_keys.append(storage_key)
    paths.extend(paths_under_upload_root_for_keys(storage_key))

    for rendition in list_drawing_renditions(db, drawing_id):
        image_key = cast(Optional[str], getattr(rendition, "image_storage_key", None))
        if image_key:
            remote_keys.append(image_key)
        paths.extend(paths_under_upload_root_for_keys(image_key))

    deduped: List[Path] = []
    seen: Set[str] = set()
    for path in paths:
        key = str(path.resolve())
        if key not in seen:
            seen.add(key)
            deduped.append(path)

    db.query(EvidenceDrawingLink).filter(
        EvidenceDrawingLink.project_id == project_id,
        EvidenceDrawingLink.drawing_id == drawing_id,
    ).delete(synchronize_session=False)

    # Highlights RESTRICT inspection_runs. ORM cascade deletes those runs before
    # the drawing row, so markups must be removed first or drawing hard-delete
    # fails while live highlights still reference a run.
    db.query(DrawingMarkup).filter(
        DrawingMarkup.drawing_id == drawing_id,
    ).delete(synchronize_session=False)

    for job in db.query(JobQueue).filter(JobQueue.project_id == project_id).all():
        payload = getattr(job, "payload", None)
        if isinstance(payload, dict) and (
            payload.get("drawing_id") == drawing_id
            or payload.get("master_drawing_id") == drawing_id
        ):
            db.delete(job)

    try:
        db.delete(drawing)
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise

    return DrawingFileCleanup(
        paths=tuple(deduped),
        remote_keys=tuple(dict.fromkeys(remote_keys)),
    )


def cleanup_drawing_files(cleanup: DrawingFileCleanup) -> None:
    """Remove local upload files and remote objects after the drawing row is gone."""
    from shutil import rmtree

    for path in cleanup.paths:
        try:
            if path.is_file():
                path.unlink(missing_ok=True)
            elif path.is_dir():
                rmtree(path, ignore_errors=True)
        except OSError:
            from observability.side_effects import log_side_effect_failed

            log_side_effect_failed(logger, "DRAWING_FILE_CLEANUP_FAILED", storage_path=str(path))

    from services import object_storage

    for key in cleanup.remote_keys:
        object_storage.delete_object(key)


def delete_drawing_hard(db: Session, project_id: int, drawing_id: int) -> None:
    """Hard-delete a drawing row, related ORM rows, evidence links, and local upload files.

    Findings' ``drawing_id`` is cleared via FK (SET NULL). ``projects.master_drawing_id``
    clears via FK when this drawing was the canonical master.
    """
    cleanup_drawing_files(delete_drawing_record(db, project_id, drawing_id))
