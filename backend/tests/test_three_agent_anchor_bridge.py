"""Unit tests for the Three-Agent Field Align <-> Procore Anchor Bridge."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

from ai.agents.anchor_schemas import Anchor, HighlightAnchorProfile, ProcoreInspectionProfile
from ai.agents.field_drawing_agent import build_highlight_anchor_profile, compute_points_bbox
from ai.agents.inspection_anchor_bridge_agent import (
    InspectionAnchorBridgeAgent,
    score_anchor_overlap,
)
from ai.agents.procore_project_agent import build_procore_inspection_profile


def _mock_db_with_spatial_rows(*, regions=None, text_elements=None, landmarks=None, survey_points=None):
    db = MagicMock()

    def _query(model):
        q = MagicMock()
        q.filter.return_value = q
        name = getattr(model, "__name__", str(model))
        if name == "DrawingRegion":
            q.all.return_value = regions or []
        elif name == "DrawingTextElement":
            q.all.return_value = text_elements or []
        elif name == "DrawingLandmark":
            q.all.return_value = landmarks or []
        elif name == "DrawingSurveyPoint":
            q.all.return_value = survey_points or []
        else:
            q.first.return_value = None
            q.all.return_value = []
        return q

    db.query.side_effect = _query
    return db


def test_agent1_extracts_spatial_anchors_without_explicit_number():
    markup = SimpleNamespace(
        id=42,
        drawing_id=10,
        page=1,
        points_json=[[0.20, 0.30], [0.25, 0.35]],
        label="Sanitary sewer trench backfill near STA 12+50",
        inspection_type="Plumbing",
        status="Passed",
    )
    region = SimpleNamespace(
        label="Level 2 North",
        geometry={"x": 0.15, "y": 0.25, "width": 0.20, "height": 0.20},
        polygon_points=None,
        location_tags=["Wing B"],
        inspection_type_tags=["Sanitary"],
    )
    text_elem = SimpleNamespace(
        text="MH-14",
        bbox_json={"x0": 0.21, "y0": 0.31, "x1": 0.24, "y1": 0.33},
    )
    survey_pt = SimpleNamespace(
        station="12+50",
        structure_label="MH-14",
        label_bbox_json={"x0": 0.20, "y0": 0.30, "x1": 0.23, "y1": 0.32},
    )

    db = _mock_db_with_spatial_rows(
        regions=[region],
        text_elements=[text_elem],
        survey_points=[survey_pt],
    )

    profile = build_highlight_anchor_profile(db, markup, project_id=7)
    assert profile.markup_id == 42
    assert profile.inspection_number is None
    assert profile.bbox == (0.20, 0.30, 0.25, 0.35)
    assert "12+50" in [a.normalized for a in profile.anchors if a.kind == "station"]
    assert "Level 2 North" in profile.anchor_values("region")
    assert "MH-14" in profile.anchor_values("landmark")


def test_agent2_builds_procore_inspection_profile_with_anchors():
    row = SimpleNamespace(
        id=99,
        procore_project_id="555",
        procore_inspection_id="9001",
        inspection_number="INSP-204",
        name="Sanitary Sewer Backfill STA 12+50",
        status="Closed",
        inspection_type="Plumbing",
        procore_url="https://app.procore.com/555/project/quality/checklists/lists/9001",
        raw_json={
            "location": {"name": "Level 2 North"},
            "description": "Verified compaction at MH-14",
            "trade": {"name": "Plumbing"},
        },
    )

    profile = build_procore_inspection_profile(row)
    assert profile.procore_inspection_id == "9001"
    assert profile.procore_url == "https://app.procore.com/555/project/quality/checklists/lists/9001"
    assert "12+50" in [a.normalized for a in profile.anchors if a.kind == "station"]
    assert "level 2 north" in [a.normalized for a in profile.anchors if a.kind == "region"]


def test_agent3_matches_highlight_to_procore_via_anchors_and_links_url():
    highlight = HighlightAnchorProfile(
        markup_id=42,
        drawing_id=10,
        project_id=7,
        page=1,
        bbox=(0.2, 0.3, 0.25, 0.35),
        inspection_number=None,
        inspection_type="Plumbing",
        status="Passed",
        notes="Backfill near MH-14",
        anchors=tuple(
            a
            for a in (
                Anchor.from_raw("station", "12+50"),
                Anchor.from_raw("region", "Level 2 North"),
                Anchor.from_raw("trade_type", "Plumbing"),
            )
            if a is not None
        ),
    )

    target = ProcoreInspectionProfile(
        procore_account_inspection_id=99,
        procore_project_id="555",
        procore_inspection_id="9001",
        inspection_number="INSP-204",
        name="Sanitary Sewer Backfill STA 12+50",
        status="Closed",
        inspection_type="Plumbing",
        procore_url="https://app.procore.com/555/project/quality/checklists/lists/9001",
        anchors=tuple(
            a
            for a in (
                Anchor.from_raw("inspection_number", "INSP-204"),
                Anchor.from_raw("station", "12+50"),
                Anchor.from_raw("region", "Level 2 North"),
                Anchor.from_raw("trade_type", "Plumbing"),
            )
            if a is not None
        ),
    )
    distractor = ProcoreInspectionProfile(
        procore_account_inspection_id=100,
        procore_project_id="555",
        procore_inspection_id="9002",
        inspection_number="INSP-205",
        name="Electrical Panel Rough-In Level 1 South",
        status="Open",
        inspection_type="Electrical",
        procore_url="https://app.procore.com/555/project/quality/checklists/lists/9002",
        anchors=tuple(
            a
            for a in (
                Anchor.from_raw("inspection_number", "INSP-205"),
                Anchor.from_raw("region", "Level 1 South"),
                Anchor.from_raw("trade_type", "Electrical"),
            )
            if a is not None
        ),
    )

    score, matched = score_anchor_overlap(highlight, target)
    assert score >= 0.45
    assert any("12+50" in m for m in matched)

    decision = asyncio.run(
        InspectionAnchorBridgeAgent().match_highlight(
            highlight,
            [distractor, target],
            preferred_procore_project_id="555",
        )
    )
    assert decision.status == "matched"
    assert decision.matched_procore_inspection_id == "9001"
    assert decision.procore_url == "https://app.procore.com/555/project/quality/checklists/lists/9001"
    assert decision.method == "anchor_bridge"


def test_compute_points_bbox_handles_list_and_empty():
    assert compute_points_bbox([[0.1, 0.2], [0.4, 0.6]]) == (0.1, 0.2, 0.4, 0.6)
    assert compute_points_bbox([]) is None
