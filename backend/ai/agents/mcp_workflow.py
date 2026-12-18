"""MCP tools for the three-agent bridge.

The middle agent is the orchestrator. It does not read drawings or Procore
accounts itself. It calls two specialist tools, then matches what they return.

- ``field.read_highlights`` — field app data agent (highlights on the drawing).
- ``procore.read_inspections`` — Procore data agent (inspections on the connected account).
- ``orchestrator.match`` — asks both specialists, then decides the links.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any, Awaitable, Callable, Optional

from sqlalchemy.orm import Session

from ai.agents.anchor_schemas import Anchor, AnchorMatchDecision, HighlightAnchorProfile, ProcoreInspectionProfile
from ai.agents.field_drawing_agent import inspect_project_master_drawing
from ai.agents.inspection_anchor_bridge_agent import InspectionAnchorBridgeAgent
from ai.agents.procore_project_agent import inspect_procore_project

ToolHandler = Callable[..., Awaitable[dict[str, Any]]]


def _anchor_payload(anchor: Anchor) -> dict[str, Any]:
    return {
        "kind": anchor.kind,
        "value": anchor.value,
        "normalized": anchor.normalized,
        "weight": anchor.weight,
    }


def _highlight_payload(profile: HighlightAnchorProfile) -> dict[str, Any]:
    body = asdict(profile)
    body["bbox"] = list(profile.bbox) if profile.bbox else None
    body["anchors"] = [_anchor_payload(anchor) for anchor in profile.anchors]
    return body


def _procore_payload(profile: ProcoreInspectionProfile) -> dict[str, Any]:
    body = asdict(profile)
    body["anchors"] = [_anchor_payload(anchor) for anchor in profile.anchors]
    return body


def _decision_payload(decision: AnchorMatchDecision) -> dict[str, Any]:
    body = asdict(decision)
    body["matched_anchors"] = list(decision.matched_anchors)
    return body


async def field_read_highlights(
    db: Session,
    *,
    project_id: int,
    drawing_id: Optional[int] = None,
    markup_id: Optional[int] = None,
) -> dict[str, Any]:
    """Field app agent: highlights and anchors on this project's drawings."""
    profiles = inspect_project_master_drawing(
        db,
        int(project_id),
        drawing_id=drawing_id,
        markup_id=markup_id,
    )
    return {
        "agent": "field",
        "tool": "field.read_highlights",
        "highlights": [_highlight_payload(profile) for profile in profiles],
    }


async def procore_read_inspections(
    db: Session,
    *,
    company_id: int,
    procore_project_id: Optional[str] = None,
    sync_from_procore: bool = True,
) -> dict[str, Any]:
    """Procore agent: inspections from the company's connected Procore account."""
    profiles = await inspect_procore_project(
        db,
        int(company_id),
        procore_project_id=procore_project_id,
        sync_from_procore=sync_from_procore,
    )
    return {
        "agent": "procore",
        "tool": "procore.read_inspections",
        "inspections": [_procore_payload(profile) for profile in profiles],
    }


async def run_three_agent_workflow(
    db: Session,
    *,
    project_id: int,
    company_id: int,
    drawing_id: Optional[int] = None,
    markup_id: Optional[int] = None,
    procore_project_id: Optional[str] = None,
    sync_from_procore: bool = True,
) -> dict[str, Any]:
    """Orchestrator. Asks the field agent and the Procore agent, then matches."""
    highlights = inspect_project_master_drawing(
        db,
        int(project_id),
        drawing_id=drawing_id,
        markup_id=markup_id,
    )
    inspections = await inspect_procore_project(
        db,
        int(company_id),
        procore_project_id=procore_project_id,
        sync_from_procore=sync_from_procore,
    )
    field_result = {
        "agent": "field",
        "tool": "field.read_highlights",
        "highlights": [_highlight_payload(profile) for profile in highlights],
    }
    procore_result = {
        "agent": "procore",
        "tool": "procore.read_inspections",
        "inspections": [_procore_payload(profile) for profile in inspections],
    }
    bridge = InspectionAnchorBridgeAgent()
    decisions = [
        await bridge.match_highlight(
            highlight,
            inspections,
            preferred_procore_project_id=procore_project_id,
        )
        for highlight in highlights
    ]
    return {
        "agent": "orchestrator",
        "tool": "orchestrator.match",
        "field": field_result,
        "procore": procore_result,
        "decisions": [_decision_payload(decision) for decision in decisions],
    }


async def orchestrator_match(db: Session, **arguments: Any) -> dict[str, Any]:
    return await run_three_agent_workflow(db, **arguments)


TOOLS: dict[str, dict[str, Any]] = {
    "field.read_highlights": {
        "agent": "field",
        "description": "Read field-app highlights and their drawing anchors for one project.",
        "handler": field_read_highlights,
        "input_schema": {
            "type": "object",
            "required": ["project_id"],
            "properties": {
                "project_id": {"type": "integer"},
                "drawing_id": {"type": "integer"},
                "markup_id": {"type": "integer"},
            },
        },
    },
    "procore.read_inspections": {
        "agent": "procore",
        "description": "Read inspections from the company's connected Procore account.",
        "handler": procore_read_inspections,
        "input_schema": {
            "type": "object",
            "required": ["company_id"],
            "properties": {
                "company_id": {"type": "integer"},
                "procore_project_id": {"type": "string"},
                "sync_from_procore": {"type": "boolean"},
            },
        },
    },
    "orchestrator.match": {
        "agent": "orchestrator",
        "description": "Ask the field and Procore agents for one project, then match highlights to inspections.",
        "handler": orchestrator_match,
        "input_schema": {
            "type": "object",
            "required": ["project_id", "company_id"],
            "properties": {
                "project_id": {"type": "integer"},
                "company_id": {"type": "integer"},
                "drawing_id": {"type": "integer"},
                "markup_id": {"type": "integer"},
                "procore_project_id": {"type": "string"},
                "sync_from_procore": {"type": "boolean"},
            },
        },
    },
}


async def call_tool(db: Session, name: str, arguments: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Run one MCP tool by name. Unknown tools return an error payload."""
    tool = TOOLS.get(name)
    if tool is None:
        return {"tool": name, "error": f"Unknown tool: {name}"}
    handler: ToolHandler = tool["handler"]
    return await handler(db, **(arguments or {}))
