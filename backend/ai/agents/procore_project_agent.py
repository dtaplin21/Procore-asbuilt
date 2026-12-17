"""Agent 2: Procore Project Agent.

Maintains a structured understanding of a company's Procore project inspections
and their metadata/anchors (inspection number, name, location/area, trade/type,
station references, notes, and direct Procore deep link URL).
"""

from __future__ import annotations

import re
from typing import Any, Optional, cast

from sqlalchemy.orm import Session

from ai.agents.anchor_schemas import Anchor, AnchorKind, ProcoreInspectionProfile
from ai.rag.procore_asbuilt_rag import EmbedFn
from models.procore_inspection_link import ProcoreAccountInspection

_STATION_RE = re.compile(r"\b(?:STA\.?\s*)?(\d+\s*\+\s*\d+(?:\.\d+)?)\b", re.IGNORECASE)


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


def _extract_str(raw: dict[str, Any], *keys: str) -> list[str]:
    found: list[str] = []
    for key in keys:
        val = raw.get(key)
        if isinstance(val, str) and val.strip():
            found.append(val.strip())
        elif isinstance(val, dict):
            for sub in ("name", "title", "node_name", "label", "full_name"):
                sub_val = val.get(sub)
                if isinstance(sub_val, str) and sub_val.strip():
                    found.append(sub_val.strip())
    return found


def build_procore_inspection_profile(
    inspection: ProcoreAccountInspection,
) -> ProcoreInspectionProfile:
    """Convert a cached ``ProcoreAccountInspection`` into a ``ProcoreInspectionProfile``."""
    raw = inspection.raw_json if isinstance(inspection.raw_json, dict) else {}
    anchors: list[Anchor] = []
    seen: set[tuple[AnchorKind, str]] = set()

    inspection_number = (inspection.inspection_number or "").strip() or None
    name = (inspection.name or "").strip() or None
    status = (inspection.status or "").strip() or None
    inspection_type = (inspection.inspection_type or "").strip() or None

    _append_unique_anchor(anchors, seen, "inspection_number", inspection_number)
    _append_unique_anchor(anchors, seen, "trade_type", inspection_type)
    _append_unique_anchor(anchors, seen, "text_label", name)

    # Extract location / region / spec / trade / notes fields from Procore raw payload
    for loc in _extract_str(raw, "location", "location_name", "area", "zone", "room", "building"):
        _append_unique_anchor(anchors, seen, "region", loc)
        for match in _STATION_RE.finditer(loc):
            _append_unique_anchor(anchors, seen, "station", match.group(1))

    for trade in _extract_str(raw, "trade", "spec_section", "inspection_type", "category"):
        _append_unique_anchor(anchors, seen, "trade_type", trade)

    for note in _extract_str(raw, "description", "notes", "comments", "summary"):
        _append_unique_anchor(anchors, seen, "notes", note)
        for match in _STATION_RE.finditer(note):
            _append_unique_anchor(anchors, seen, "station", match.group(1))

    if name:
        for match in _STATION_RE.finditer(name):
            _append_unique_anchor(anchors, seen, "station", match.group(1))

    # Include landmark/structure references if present in raw_json
    for landmark in _extract_str(raw, "structure", "manhole", "equipment", "asset"):
        _append_unique_anchor(anchors, seen, "landmark", landmark)

    return ProcoreInspectionProfile(
        procore_account_inspection_id=(
            int(cast(int, inspection.id)) if inspection.id is not None else None
        ),
        procore_project_id=str(inspection.procore_project_id),
        procore_inspection_id=str(inspection.procore_inspection_id),
        inspection_number=inspection_number,
        name=name,
        status=status,
        inspection_type=inspection_type,
        procore_url=inspection.procore_url,
        anchors=tuple(anchors),
    )


class ProcoreProjectAgent:
    """Agent 2: understands a company's Procore project inspections and anchors."""

    async def inspect_procore_project(
        self,
        db: Session,
        company_id: int,
        *,
        procore_project_id: Optional[str] = None,
        sync_from_procore: bool = False,
        procore_client: Any = None,
        embed_fn: Optional[EmbedFn] = None,
    ) -> list[ProcoreInspectionProfile]:
        if sync_from_procore:
            from ai.agents.procore_inspection_agent import sync_procore_account_inspections

            await sync_procore_account_inspections(
                db,
                company_id,
                procore_client=procore_client,
                embed_fn=embed_fn,
            )

        query = db.query(ProcoreAccountInspection).filter(
            ProcoreAccountInspection.company_id == company_id
        )
        if procore_project_id:
            query = query.filter(
                ProcoreAccountInspection.procore_project_id == str(procore_project_id)
            )
        rows = query.order_by(ProcoreAccountInspection.id.asc()).all()
        return [build_procore_inspection_profile(row) for row in rows]


async def inspect_procore_project(
    db: Session,
    company_id: int,
    *,
    procore_project_id: Optional[str] = None,
    sync_from_procore: bool = False,
    procore_client: Any = None,
    embed_fn: Optional[EmbedFn] = None,
) -> list[ProcoreInspectionProfile]:
    """Convenience entry point for Agent 2."""
    return await ProcoreProjectAgent().inspect_procore_project(
        db,
        company_id,
        procore_project_id=procore_project_id,
        sync_from_procore=sync_from_procore,
        procore_client=procore_client,
        embed_fn=embed_fn,
    )
