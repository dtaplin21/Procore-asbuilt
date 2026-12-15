"""Structured failures for inspection placement (strict dev mode)."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from errors import InspectionPlacementError

INSPECTION_NO_CANDIDATES = "INSPECTION_NO_CANDIDATES"
INSPECTION_NO_FUSED_WINNER = "INSPECTION_NO_FUSED_WINNER"
INSPECTION_NO_ANCHOR_BBOX = "INSPECTION_NO_ANCHOR_BBOX"
INSPECTION_NO_MASTER_SHEET_LINE = "INSPECTION_NO_MASTER_SHEET_LINE"
INSPECTION_NO_ANCHOR_INTERSECTING_LINE = "INSPECTION_NO_ANCHOR_INTERSECTING_LINE"
INSPECTION_INVALID_SCOPE = "INSPECTION_INVALID_SCOPE"
MASTER_SHEET_GRAPH_MISSING = "MASTER_SHEET_GRAPH_MISSING"
MASTER_SHEET_LINES_NOT_PLACABLE = "MASTER_SHEET_LINES_NOT_PLACABLE"

__all__ = [
    "INSPECTION_NO_CANDIDATES",
    "INSPECTION_NO_FUSED_WINNER",
    "INSPECTION_NO_ANCHOR_BBOX",
    "INSPECTION_NO_MASTER_SHEET_LINE",
    "INSPECTION_NO_ANCHOR_INTERSECTING_LINE",
    "INSPECTION_INVALID_SCOPE",
    "MASTER_SHEET_GRAPH_MISSING",
    "MASTER_SHEET_LINES_NOT_PLACABLE",
    "InspectionPlacementError",
    "placement_strict_enabled",
    "inspection_placement_error_from_value_error",
]


def __getattr__(name: str):
    if name == "InspectionPlacementError":
        from errors import InspectionPlacementError

        return InspectionPlacementError
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def placement_strict_enabled() -> bool:
    from config import settings

    return bool(settings.inspection_placement_strict)


def inspection_placement_error_from_value_error(exc: ValueError) -> InspectionPlacementError:
    """Map ``[CODE] message`` ValueErrors from scope tracing to structured placement errors."""
    import re

    from errors import InspectionPlacementError

    msg = str(exc)
    match = re.match(r"^\[([A-Z0-9_]+)\]\s*(.*)$", msg, flags=re.DOTALL)
    if match:
        return InspectionPlacementError(match.group(1), match.group(2).strip())
    return InspectionPlacementError(INSPECTION_NO_MASTER_SHEET_LINE, msg)
