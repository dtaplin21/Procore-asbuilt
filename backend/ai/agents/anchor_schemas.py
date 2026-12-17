"""Shared anchor schemas for the three-agent Field Align <-> Procore bridge.

Agent 1 (FieldDrawingAgent) emits ``HighlightAnchorProfile`` objects.
Agent 2 (ProcoreProjectAgent) emits ``ProcoreInspectionProfile`` objects.
Agent 3 (InspectionAnchorBridgeAgent) compares both profiles and emits
``AnchorMatchDecision`` objects that persist to ``InspectionProcoreLink``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal, Optional

AnchorKind = Literal[
    "inspection_number",
    "station",
    "region",
    "landmark",
    "text_label",
    "trade_type",
    "notes",
]

ANCHOR_DEFAULT_WEIGHTS: dict[AnchorKind, float] = {
    "inspection_number": 1.0,
    "station": 0.45,
    "region": 0.35,
    "landmark": 0.30,
    "text_label": 0.20,
    "trade_type": 0.25,
    "notes": 0.15,
}


def normalize_anchor_text(value: str) -> str:
    """Canonical lowercase alphanumeric token string for cross-system anchor matching."""
    return re.sub(r"[^a-z0-9]+", " ", (value or "").strip().lower()).strip()


def normalize_station_token(value: str) -> str:
    """Normalize station strings like ``STA 12+50`` -> ``12+50``."""
    match = re.search(r"(\d+\s*\+\s*\d+(?:\.\d+)?)", value or "")
    if match:
        return re.sub(r"\s+", "", match.group(1))
    return normalize_anchor_text(value)


@dataclass(frozen=True)
class Anchor:
    """A single normalized clue extracted from either Field Align or Procore."""

    kind: AnchorKind
    value: str
    normalized: str
    weight: float = 0.25

    @classmethod
    def from_raw(
        cls,
        kind: AnchorKind,
        value: str,
        *,
        weight: Optional[float] = None,
    ) -> Optional["Anchor"]:
        cleaned = (value or "").strip()
        if not cleaned:
            return None
        normalized = (
            normalize_station_token(cleaned)
            if kind == "station"
            else normalize_anchor_text(cleaned)
        )
        if not normalized:
            return None
        return cls(
            kind=kind,
            value=cleaned,
            normalized=normalized,
            weight=ANCHOR_DEFAULT_WEIGHTS[kind] if weight is None else weight,
        )


@dataclass(frozen=True)
class HighlightAnchorProfile:
    """Structured snapshot of one highlighted area on a Field Align master drawing."""

    markup_id: int
    drawing_id: int
    project_id: Optional[int]
    page: int
    bbox: Optional[tuple[float, float, float, float]]  # (x0, y0, x1, y1) in [0, 1]
    inspection_number: Optional[str]
    inspection_type: Optional[str]
    status: Optional[str]
    notes: str
    anchors: tuple[Anchor, ...] = field(default_factory=tuple)

    def anchor_values(self, kind: AnchorKind) -> list[str]:
        return [a.value for a in self.anchors if a.kind == kind]


@dataclass(frozen=True)
class ProcoreInspectionProfile:
    """Structured snapshot of one inspection on a company's Procore project."""

    procore_account_inspection_id: Optional[int]
    procore_project_id: str
    procore_inspection_id: str
    inspection_number: Optional[str]
    name: Optional[str]
    status: Optional[str]
    inspection_type: Optional[str]
    procore_url: Optional[str]
    anchors: tuple[Anchor, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class AnchorMatchDecision:
    """Result of Agent 3 matching a Field Align highlight to a Procore inspection."""

    markup_id: int
    matched_procore_inspection_id: Optional[str]
    procore_project_id: Optional[str]
    procore_inspection_name: Optional[str]
    procore_url: Optional[str]
    status: Literal["matched", "unmatched", "ambiguous", "error"]
    confidence: Optional[float]
    method: str
    matched_anchors: tuple[str, ...] = field(default_factory=tuple)
    reason: str = ""
