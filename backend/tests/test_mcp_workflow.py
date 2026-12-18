"""The orchestrator talks to the field and Procore agents through their tools."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from ai.agents.anchor_schemas import AnchorMatchDecision, HighlightAnchorProfile, ProcoreInspectionProfile
from ai.agents.mcp_workflow import TOOLS, call_tool, run_three_agent_workflow


def _highlight() -> HighlightAnchorProfile:
    return HighlightAnchorProfile(
        markup_id=4,
        drawing_id=8,
        project_id=2,
        page=1,
        bbox=(0.1, 0.2, 0.3, 0.4),
        inspection_number="204",
        inspection_type="Plumbing",
        status="Passed",
        notes="",
        anchors=(),
    )


def _inspection() -> ProcoreInspectionProfile:
    return ProcoreInspectionProfile(
        procore_account_inspection_id=1,
        procore_project_id="99",
        procore_inspection_id="555",
        inspection_number="204",
        name="Sanitary",
        status="open",
        inspection_type="Plumbing",
        procore_url="https://app.procore.com/inspections/555",
        anchors=(),
    )


def test_tool_catalog_has_one_tool_per_agent() -> None:
    assert TOOLS["field.read_highlights"]["agent"] == "field"
    assert TOOLS["procore.read_inspections"]["agent"] == "procore"
    assert TOOLS["orchestrator.match"]["agent"] == "orchestrator"


def test_orchestrator_asks_both_specialists_then_matches() -> None:
    highlight = _highlight()
    inspection = _inspection()
    decision = AnchorMatchDecision(
        markup_id=4,
        matched_procore_inspection_id="555",
        procore_project_id="99",
        procore_inspection_name="Sanitary",
        procore_url="https://app.procore.com/inspections/555",
        status="matched",
        confidence=0.99,
        method="exact_number",
        matched_anchors=("inspection_number:204",),
        reason="Exact inspection number anchor match (204).",
    )
    bridge = MagicMock()
    bridge.match_highlight = AsyncMock(return_value=decision)

    with (
        patch(
            "ai.agents.mcp_workflow.inspect_project_master_drawing",
            return_value=[highlight],
        ) as field_agent,
        patch(
            "ai.agents.mcp_workflow.inspect_procore_project",
            new=AsyncMock(return_value=[inspection]),
        ) as procore_agent,
        patch(
            "ai.agents.mcp_workflow.InspectionAnchorBridgeAgent",
            return_value=bridge,
        ),
    ):
        result = asyncio.run(
            run_three_agent_workflow(
                MagicMock(),
                project_id=2,
                company_id=7,
                procore_project_id="99",
            )
        )

    field_agent.assert_called_once()
    assert field_agent.call_args.args[1] == 2
    procore_agent.assert_awaited_once()
    assert procore_agent.await_args.args[1] == 7
    assert procore_agent.await_args.kwargs["sync_from_procore"] is True
    bridge.match_highlight.assert_awaited_once()
    assert result["decisions"][0]["status"] == "matched"
    assert result["field"]["highlights"][0]["markup_id"] == 4
    assert result["procore"]["inspections"][0]["procore_inspection_id"] == "555"


def test_unknown_tool_is_rejected() -> None:
    result = asyncio.run(call_tool(MagicMock(), "field.delete_everything"))
    assert result["error"] == "Unknown tool: field.delete_everything"
