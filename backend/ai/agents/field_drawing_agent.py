"""Agent 1: Field Align Master Drawing Agent.

Builds a structured understanding of a project's master drawing and all of its
markings/highlights. For each highlighted area, extracts spatial and contextual
anchors from:
- Highlight label metadata (inspectionNumber, notes), inspection_type, status
- Overlapping/nearby DrawingRegion names and location/inspection-type tags
- Nearby DrawingTextElement OCR/PDF tokens (within an expanded margin)
- Nearby DrawingLandmark structures
- Nearby DrawingSurveyPoint stations and structure labels
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterable, Optional, cast

from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from ai.agents.anchor_schemas import Anchor, AnchorKind, HighlightAnchorProfile
from models.drawing_landmark import DrawingLandmark
from models.drawing_markup import DrawingMarkup
from models.drawing_region import DrawingRegion
from models.drawing_survey_point import DrawingSurveyPoint
from models.drawing_text_element import DrawingTextElement
from models.models import Drawing, Project

INSPECTION_HIGHLIGHT_PREFIX = "Inspected:"
_STATION_RE = re.compile(r"\b(?:STA\.?\s*)?(\d+\s*\+\s*\d+(?:\.\d+)?)\b", re.IGNORECASE)
_DEFAULT_SPATIAL_MARGIN = 0.04  # 4% of page width/height around a highlight


def compute_points_bbox(
    points_json: Any,
) -> Optional[tuple[float, float, float, float]]:
    """Compute fractional ``(x0, y0, x1, y1)`` bbox from ``DrawingMarkup.points_json``."""
    if not isinstance(points_json, list) or not points_json:
        return None
    xs: list[float] = []
    ys: list[float] = []
    for pt in points_json:
        if isinstance(pt, (list, tuple)) and len(pt) >= 2:
            try:
                xs.append(float(pt[0]))
                ys.append(float(pt[1]))
            except (TypeError, ValueError):
                continue
        elif isinstance(pt, dict) and "x" in pt and "y" in pt:
            try:
                xs.append(float(pt["x"]))
                ys.append(float(pt["y"]))
            except (TypeError, ValueError):
                continue
    if not xs or not ys:
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def _parse_bbox_json(raw: Any) -> Optional[tuple[float, float, float, float]]:
    """Parse common bbox JSON shapes: dict {x,y,width,height} / {x0,y0,x1,y1} or [x0,y0,x1,y1]."""
    if isinstance(raw, dict):
        if all(k in raw for k in ("x0", "y0", "x1", "y1")):
            try:
                return (float(raw["x0"]), float(raw["y0"]), float(raw["x1"]), float(raw["y1"]))
            except (TypeError, ValueError):
                return None
        if all(k in raw for k in ("x", "y", "width", "height")):
            try:
                x = float(raw["x"])
                y = float(raw["y"])
                return (x, y, x + float(raw["width"]), y + float(raw["height"]))
            except (TypeError, ValueError):
                return None
        if "points" in raw:
            return compute_points_bbox(raw["points"])
    elif isinstance(raw, (list, tuple)) and len(raw) == 4 and all(
        isinstance(v, (int, float)) for v in raw
    ):
        return (float(raw[0]), float(raw[1]), float(raw[2]), float(raw[3]))
    return None


def _bboxes_intersect(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
    *,
    margin: float = 0.0,
) -> bool:
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    return not (
        (ax1 + margin) < bx0
        or (ax0 - margin) > bx1
        or (ay1 + margin) < by0
        or (ay0 - margin) > by1
    )


def _parse_highlight_label(label: Optional[str]) -> tuple[Optional[str], str]:
    """Return ``(inspection_number, notes)`` from a ``DrawingMarkup.label``."""
    if not label:
        return None, ""
    if label.startswith(INSPECTION_HIGHLIGHT_PREFIX):
        try:
            parsed = json.loads(label[len(INSPECTION_HIGHLIGHT_PREFIX) :])
            if isinstance(parsed, dict):
                num = str(parsed.get("inspectionNumber") or "").strip() or None
                notes = str(parsed.get("notes") or "").strip()
                return num, notes
        except (ValueError, TypeError):
            pass
    return None, label.strip()


def _append_unique_anchor(
    anchors: list[Anchor],
    seen: set[tuple[AnchorKind, str]],
    kind: AnchorKind,
    value: Optional[str],
) -> None:
    if not value:
        return
    anchor = Anchor.from_raw(kind, value)
    if not anchor:
        return
    key = (anchor.kind, anchor.normalized)
    if key in seen:
        return
    seen.add(key)
    anchors.append(anchor)


def _safe_query_all(query_fn) -> list[Any]:
    """Run an optional spatial index query, returning [] if the table is absent in minimal test DBs."""
    try:
        return list(query_fn())
    except OperationalError:
        return []


def build_highlight_anchor_profile(
    db: Session,
    markup: DrawingMarkup,
    *,
    project_id: Optional[int] = None,
    spatial_margin: float = _DEFAULT_SPATIAL_MARGIN,
) -> HighlightAnchorProfile:
    """Extract all spatial and semantic anchors for a single ``DrawingMarkup``."""
    drawing_id = int(cast(int, markup.drawing_id))
    page = int(cast(int, markup.page) or 1)
    if project_id is None:
        drawing = db.query(Drawing).filter(Drawing.id == drawing_id).first()
        project_id = int(cast(int, drawing.project_id)) if drawing and drawing.project_id else None

    bbox = compute_points_bbox(markup.points_json)
    inspection_number, notes = _parse_highlight_label(markup.label)
    inspection_type = (markup.inspection_type or "").strip() or None
    status = (markup.status or "").strip() or None

    anchors: list[Anchor] = []
    seen: set[tuple[AnchorKind, str]] = set()

    _append_unique_anchor(anchors, seen, "inspection_number", inspection_number)
    _append_unique_anchor(anchors, seen, "trade_type", inspection_type)
    _append_unique_anchor(anchors, seen, "notes", notes)

    for match in _STATION_RE.finditer(notes):
        _append_unique_anchor(anchors, seen, "station", match.group(1))

    if bbox is not None:
        # 1. Overlapping/nearby DrawingRegion rows
        regions = _safe_query_all(
            lambda: db.query(DrawingRegion)
            .filter(
                DrawingRegion.master_drawing_id == drawing_id,
                DrawingRegion.page == page,
            )
            .all()
        )
        for region in regions:
            region_bbox = _parse_bbox_json(region.geometry) or compute_points_bbox(
                region.polygon_points
            )
            if region_bbox and _bboxes_intersect(bbox, region_bbox, margin=spatial_margin):
                _append_unique_anchor(anchors, seen, "region", cast(Optional[str], region.label))
                for tag in cast(Iterable[str], region.location_tags or ()):
                    _append_unique_anchor(anchors, seen, "region", tag)
                for tag in cast(Iterable[str], region.inspection_type_tags or ()):
                    _append_unique_anchor(anchors, seen, "trade_type", tag)

        # 2. Nearby DrawingTextElement OCR/PDF tokens
        text_elements = _safe_query_all(
            lambda: db.query(DrawingTextElement)
            .filter(
                DrawingTextElement.master_drawing_id == drawing_id,
                DrawingTextElement.page == page,
            )
            .all()
        )
        for elem in text_elements:
            elem_bbox = _parse_bbox_json(elem.bbox_json)
            if elem_bbox and _bboxes_intersect(bbox, elem_bbox, margin=spatial_margin):
                text_val = str(elem.text or "").strip()
                if len(text_val) >= 2:
                    _append_unique_anchor(anchors, seen, "text_label", text_val)
                    for match in _STATION_RE.finditer(text_val):
                        _append_unique_anchor(anchors, seen, "station", match.group(1))

        # 3. Nearby DrawingLandmark rows
        landmarks = _safe_query_all(
            lambda: db.query(DrawingLandmark)
            .filter(
                DrawingLandmark.drawing_id == drawing_id,
                DrawingLandmark.page == page,
            )
            .all()
        )
        for lm in landmarks:
            lm_bbox = _parse_bbox_json(lm.bbox_json)
            if lm_bbox and _bboxes_intersect(bbox, lm_bbox, margin=spatial_margin):
                _append_unique_anchor(anchors, seen, "landmark", cast(Optional[str], lm.landmark_type))
                meta = lm.meta_json if isinstance(lm.meta_json, dict) else {}
                for key in ("label", "name", "structure_label"):
                    val = meta.get(key)
                    if isinstance(val, str):
                        _append_unique_anchor(anchors, seen, "landmark", val)

        # 4. Nearby DrawingSurveyPoint rows
        survey_points = _safe_query_all(
            lambda: db.query(DrawingSurveyPoint)
            .filter(
                DrawingSurveyPoint.drawing_id == drawing_id,
                DrawingSurveyPoint.page == page,
            )
            .all()
        )
        for sp in survey_points:
            sp_bbox = _parse_bbox_json(sp.label_bbox_json)
            if sp_bbox and _bboxes_intersect(bbox, sp_bbox, margin=spatial_margin):
                _append_unique_anchor(anchors, seen, "station", cast(Optional[str], sp.station))
                _append_unique_anchor(
                    anchors, seen, "landmark", cast(Optional[str], sp.structure_label)
                )

    return HighlightAnchorProfile(
        markup_id=int(cast(int, markup.id)),
        drawing_id=drawing_id,
        project_id=project_id,
        page=page,
        bbox=bbox,
        inspection_number=inspection_number,
        inspection_type=inspection_type,
        status=status,
        notes=notes,
        anchors=tuple(anchors),
    )


class FieldDrawingAgent:
    """Agent 1: inspects a Field Align project's master drawing and all of its markings."""

    def __init__(self, *, spatial_margin: float = _DEFAULT_SPATIAL_MARGIN) -> None:
        self.spatial_margin = spatial_margin

    def inspect_project_master_drawing(
        self,
        db: Session,
        project_id: int,
        *,
        drawing_id: Optional[int] = None,
        markup_id: Optional[int] = None,
    ) -> list[HighlightAnchorProfile]:
        project = db.query(Project).filter(Project.id == project_id).first()
        target_drawing_id = drawing_id
        if target_drawing_id is None and project is not None:
            target_drawing_id = cast(Optional[int], project.master_drawing_id)

        query = db.query(DrawingMarkup).filter(DrawingMarkup.deleted_at.is_(None))
        if markup_id is not None:
            query = query.filter(DrawingMarkup.id == markup_id)
        elif target_drawing_id is not None:
            query = query.filter(DrawingMarkup.drawing_id == target_drawing_id)
        else:
            drawing_ids = [
                int(cast(int, row.id))
                for row in db.query(Drawing.id).filter(Drawing.project_id == project_id).all()
            ]
            if not drawing_ids:
                return []
            query = query.filter(DrawingMarkup.drawing_id.in_(drawing_ids))

        markups = query.order_by(DrawingMarkup.id.asc()).all()
        return [
            build_highlight_anchor_profile(
                db,
                markup,
                project_id=project_id,
                spatial_margin=self.spatial_margin,
            )
            for markup in markups
        ]


def inspect_project_master_drawing(
    db: Session,
    project_id: int,
    *,
    drawing_id: Optional[int] = None,
    markup_id: Optional[int] = None,
) -> list[HighlightAnchorProfile]:
    """Convenience entry point for Agent 1."""
    return FieldDrawingAgent().inspect_project_master_drawing(
        db,
        project_id,
        drawing_id=drawing_id,
        markup_id=markup_id,
    )
