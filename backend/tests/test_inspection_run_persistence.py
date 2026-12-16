"""Loading a run's drawing, placing overlays, and creating a finding."""

from types import SimpleNamespace
from typing import cast

from sqlalchemy.orm import Session

from ai.pipelines.inspection_run_persistence import (
    attach_finding_to_overlays,
    create_and_persist_finding,
    load_evidence_and_master,
    map_and_persist_overlays,
    resolve_region_geometries,
    should_create_finding,
)
from models.models import Project
from services.drawing_store import create_drawing
from services.inspection_run_store import create_inspection_run
from services.storage import StorageService


def test_finding_rules() -> None:
    assert should_create_finding("fail", None) is True
    assert should_create_finding("mixed", 0.95) is True
    assert should_create_finding("pass", 0.5) is True
    assert should_create_finding("pass", 0.9) is False
    assert create_and_persist_finding(
        cast(Session, None),
        {"run": SimpleNamespace(project_id=1), "master_drawing": None, "inspection_result": None},
    ) is None


def test_load_missing_drawing_and_place_overlay(db_session: Session, project: Project) -> None:
    missing = load_evidence_and_master(
        db_session,
        cast(object, SimpleNamespace(master_drawing_id=999999999, evidence_id=None)),
    )
    assert missing["error"] == "Master drawing not found"

    pid = cast(int, project.id)
    drawing = create_drawing(
        db_session,
        pid,
        source="upload",
        name="master.pdf",
        storage_key=None,
        content_type="application/pdf",
    )
    master_id = cast(int, drawing.id)
    run = create_inspection_run(db_session, pid, master_id)
    loaded = load_evidence_and_master(db_session, run)
    assert loaded["error"] is None
    assert loaded["master_drawing"].id == master_id

    region = StorageService(db_session).create_drawing_region(
        master_id,
        label="Roof",
        page=1,
        geometry={"type": "rect", "x": 0.2, "y": 0.3, "width": 0.1, "height": 0.1},
    )
    matched = resolve_region_geometries(
        db_session,
        master_id,
        cast(object, SimpleNamespace(meta={"region_label": "roof"})),
    )
    assert matched[0][0]["x"] == 0.2
    assert "unmapped" not in matched[0][1]

    missed = resolve_region_geometries(
        db_session,
        master_id,
        cast(object, SimpleNamespace(meta={"region_label": "missing"})),
    )
    assert missed[0][1]["unmapped"] is True

    result = SimpleNamespace(outcome="mixed", notes="Check the slope")
    overlays = map_and_persist_overlays(
        db_session,
        {
            "run": run,
            "master_drawing": drawing,
            "evidence": SimpleNamespace(meta={"region_id": int(region.id)}),
            "inspection_result": result,
            "vocabulary_terms": [],
        },
    )
    assert len(overlays) == 1
    assert overlays[0].status == "unknown"

    finding = create_and_persist_finding(
        db_session,
        {
            "run": run,
            "evidence": SimpleNamespace(title="Roof report"),
            "master_drawing": drawing,
            "inspection_result": result,
            "confidence": None,
        },
    )
    assert finding is not None
    assert finding.severity == "medium"
    attach_finding_to_overlays(db_session, overlays, finding)
    assert overlays[0].meta["finding_id"] == finding.id

    passed = create_and_persist_finding(
        db_session,
        {
            "run": run,
            "evidence": None,
            "master_drawing": drawing,
            "inspection_result": SimpleNamespace(outcome="pass", notes="ok"),
            "confidence": 0.95,
        },
    )
    assert passed is None
