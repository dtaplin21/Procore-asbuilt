"""Tests for the Procore inspection AI agent, twice-daily scheduler, and API routes."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from ai.agents import inspection_anchor_bridge_agent as bridge_module
from ai.agents.procore_inspection_agent import (
    build_procore_inspection_url,
    extract_procore_inspection_number,
    match_inspection_number_to_procore,
    normalize_inspection_number,
    parse_app_highlight_label,
    parse_inspection_highlight,
    reconcile_company_inspection_links,
    run_procore_inspection_agent_sync,
)
from api.routes import procore_inspection_links as links_route
from main import app
from models.base import Base
from models.drawing_inspection_layer import DrawingInspectionLayer
from models.drawing_markup import DrawingMarkup
from models.inspection_discrepancy import InspectionDiscrepancy
from models.models import Company, Drawing, JobQueue, ProcoreConnection, Project, User, UserCompany
from models.procore_inspection_link import (
    InspectionProcoreLink,
    ProcoreAccountInspection,
)
from models.rag_document import RagDocument
from services.procore_sync_scheduler import (
    PROCORE_INSPECTION_SYNC_JOB_TYPE,
    maybe_enqueue_scheduled_procore_syncs,
)


class _FakeProcoreClient:
    def __init__(self, projects, inspections_by_project, failing_projects=None):
        self._projects = projects
        self._inspections = inspections_by_project
        self._failing = set(failing_projects or [])

    async def get_projects(self, company_id=None):
        return list(self._projects)

    async def get_checklist_lists(self, project_id, company_id=None, params=None):
        if str(project_id) in self._failing:
            raise RuntimeError("403 Forbidden")
        return list(self._inspections.get(str(project_id), []))


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(
        engine,
        tables=[
            User.__table__,
            Company.__table__,
            UserCompany.__table__,
            Project.__table__,
            Drawing.__table__,
            ProcoreConnection.__table__,
            JobQueue.__table__,
            DrawingInspectionLayer.__table__,
            DrawingMarkup.__table__,
            ProcoreAccountInspection.__table__,
            InspectionProcoreLink.__table__,
            RagDocument.__table__,
            InspectionDiscrepancy.__table__,
        ],
    )
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    s = Session()
    try:
        user = User(id=1, email="inspector@example.com")
        company = Company(id=1, name="Acme Builders", procore_company_id="pc-100")
        project = Project(
            id=1,
            company_id=1,
            procore_project_id="555",
            name="Demo Plaza B",
        )
        drawing = Drawing(
            id=10,
            project_id=1,
            source="upload",
            name="Master.pdf",
            processing_status="ready",
        )
        s.add_all([user, company, project, drawing])
        s.commit()
        yield s
    finally:
        s.close()


def test_extract_and_normalize_inspection_numbers():
    assert extract_procore_inspection_number({"number": "INS-1042"}) == "INS-1042"
    assert extract_procore_inspection_number({"name": "Concrete Pour #0042"}) == "0042"
    assert normalize_inspection_number("INS-0042") == ("INS0042", "42")
    assert normalize_inspection_number("#42") == ("42", "42")


def test_build_procore_inspection_url():
    assert build_procore_inspection_url("555", "999").endswith(
        "/555/project/checklists/lists/999"
    )
    assert (
        build_procore_inspection_url(
            "555", "999", {"web_url": "https://app.procore.com/custom/999"}
        )
        == "https://app.procore.com/custom/999"
    )


def test_match_inspection_number_deterministic_and_ai_fallback(db_session):
    c1 = ProcoreAccountInspection(
        company_id=1,
        procore_project_id="555",
        procore_project_name="Demo Plaza B",
        procore_inspection_id="9001",
        inspection_number="1042",
        name="Underground Conduit Rough-In",
        procore_url="https://app.procore.com/555/project/checklists/lists/9001",
    )
    c2 = ProcoreAccountInspection(
        company_id=1,
        procore_project_id="555",
        procore_project_name="Demo Plaza B",
        procore_inspection_id="9002",
        inspection_number="2000",
        name="Firestopping Wall Penetration",
        procore_url="https://app.procore.com/555/project/checklists/lists/9002",
    )

    # Exact match
    exact = asyncio.run(match_inspection_number_to_procore("1042", [c1, c2]))
    assert exact.status == "matched"
    assert exact.method == "exact_number"
    assert exact.matched is c1

    # Normalized match (INS-1042 <-> 1042)
    norm = asyncio.run(match_inspection_number_to_procore("INS-1042", [c1, c2]))
    assert norm.status == "matched"
    assert norm.method == "normalized_number"
    assert norm.matched is c1

    # AI agent fallback when number doesn't match deterministically
    async def fake_ai(app_num, notes, proj_name, pool):
        return ("9002", 0.88, "Notes mention firestopping penetration matching checklist #2000.")

    ai_res = asyncio.run(
        match_inspection_number_to_procore(
            "FS-WEST-A",
            [c1, c2],
            notes="Checked firestopping wall penetration on west wing",
            ai_matcher=fake_ai,
        )
    )
    assert ai_res.status == "matched"
    assert ai_res.method == "ai_agent"
    assert ai_res.matched is c2
    assert ai_res.confidence == pytest.approx(0.88)

    # Hallucinated AI ID is rejected cleanly
    async def bad_ai(app_num, notes, proj_name, pool):
        return ("999999", 0.9, "Hallucinated")

    bad_res = asyncio.run(
        match_inspection_number_to_procore("UNKNOWN-99", [c1, c2], ai_matcher=bad_ai)
    )
    assert bad_res.status == "unmatched"
    assert bad_res.matched is None


def test_full_agent_sync_crawls_procore_and_links_highlights(db_session):
    m1 = DrawingMarkup(
        drawing_id=10,
        page=1,
        kind="polyline",
        points_json=[[0.1, 0.2], [0.8, 0.2]],
        label='Inspected:{"inspectionNumber":"INS-1042","notes":"Passed conduit check"}',
        status="Passed",
        color="#22C55E",
        created_by="inspector",
    )
    m2 = DrawingMarkup(
        drawing_id=10,
        page=1,
        kind="polyline",
        points_json=[[0.1, 0.6], [0.8, 0.6]],
        label='Inspected:{"inspectionNumber":"INS-9999","notes":"Not yet in Procore"}',
        status="Failed",
        color="#EF4444",
        created_by="inspector",
    )
    db_session.add_all([m1, m2])
    db_session.commit()

    fake_client = _FakeProcoreClient(
        projects=[
            {"id": "555", "name": "Demo Plaza B"},
            {"id": "777", "name": "Restricted Project"},
        ],
        inspections_by_project={
            "555": [
                {
                    "id": "9001",
                    "number": "1042",
                    "name": "Conduit Rough-In #1042",
                    "status": "Open",
                }
            ]
        },
        failing_projects={"777"},
    )

    summary = asyncio.run(
        run_procore_inspection_agent_sync(
            db_session,
            company_id=1,
            user_id="procore-user-1",
            procore_company_id="pc-100",
            client=fake_client,
        )
    )

    assert summary["projects_scanned"] == 2
    assert summary["inspections_synced"] == 1
    assert len(summary["errors"]) == 1
    assert summary["links_matched"] == 1
    assert summary["links_unmatched"] == 1

    links = db_session.query(InspectionProcoreLink).order_by(InspectionProcoreLink.id.asc()).all()
    assert len(links) == 2
    matched_link = next(l for l in links if l.markup_id == m1.id)
    assert matched_link.match_status == "matched"
    assert matched_link.procore_url is not None
    assert matched_link.procore_url.endswith("/555/project/checklists/lists/9001")

    unmatched_link = next(l for l in links if l.markup_id == m2.id)
    assert unmatched_link.match_status == "unmatched"
    assert unmatched_link.procore_url is None


def test_twice_daily_scheduler_enqueues_every_12_hours(db_session):
    now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    conn = ProcoreConnection(
        company_id=1,
        procore_user_id="procore-user-1",
        access_token="tok",
        refresh_token="ref",
        token_expires_at=now + timedelta(hours=2),
        is_active=True,
    )
    db_session.add(conn)
    db_session.commit()

    # Never synced -> enqueues immediately
    jobs = maybe_enqueue_scheduled_procore_syncs(db_session, interval_hours=12.0, now=now)
    assert len(jobs) == 1
    assert jobs[0].job_type == PROCORE_INSPECTION_SYNC_JOB_TYPE

    # Calling again while pending -> deduplicated
    assert maybe_enqueue_scheduled_procore_syncs(db_session, interval_hours=12.0, now=now) == []

    # Mark job completed at `now`
    jobs[0].status = "completed"
    jobs[0].completed_at = now
    db_session.commit()

    # 6 hours later -> NOT due yet
    assert (
        maybe_enqueue_scheduled_procore_syncs(
            db_session, interval_hours=12.0, now=now + timedelta(hours=6)
        )
        == []
    )

    # 12 hours later -> DUE for second daily run!
    second = maybe_enqueue_scheduled_procore_syncs(
        db_session, interval_hours=12.0, now=now + timedelta(hours=12)
    )
    assert len(second) == 1
    assert second[0].id != jobs[0].id


def test_api_routes_list_links_and_sync_status(db_session):
    cached = ProcoreAccountInspection(
        company_id=1,
        procore_project_id="555",
        procore_project_name="Demo Plaza B",
        procore_inspection_id="9001",
        inspection_number="1042",
        name="Conduit Rough-In",
        procore_url="https://app.procore.com/555/project/checklists/lists/9001",
    )
    markup = DrawingMarkup(
        drawing_id=10,
        page=1,
        kind="polyline",
        points_json=[[0.1, 0.2], [0.8, 0.2]],
        label='Inspected:{"inspectionNumber":"INS-1042","notes":"Looks good"}',
        status="Passed",
        color="#22C55E",
        created_by="inspector",
    )
    db_session.add_all([cached, markup])
    db_session.commit()

    def _override_db():
        yield db_session

    app.dependency_overrides[links_route.get_db] = _override_db
    try:
        client = TestClient(app)

        # Lazily reconciles and returns matched Procore URL
        res = client.get("/api/drawings/10/inspection-links")
        assert res.status_code == 200
        body = res.json()
        assert len(body) == 1
        assert body[0]["markupId"] == markup.id
        assert body[0]["matchStatus"] == "matched"
        assert body[0]["procoreUrl"] == "https://app.procore.com/555/project/checklists/lists/9001"

        # Without active ProcoreConnection, manual sync returns not-connected
        sync_res = client.post("/api/procore/inspection-sync?project_id=1")
        assert sync_res.status_code == 404
        assert sync_res.json()["error"]["code"] == "PROCORE_NOT_CONNECTED"

        # Status endpoint reports disconnected cleanly
        status_res = client.get("/api/procore/inspection-sync/status?project_id=1")
        assert status_res.status_code == 200
        assert status_res.json()["connected"] is False
        assert status_res.json()["intervalHours"] == 12.0
    finally:
        app.dependency_overrides.pop(links_route.get_db, None)


def test_parse_inspection_highlight_accepts_unnumbered_labels():
    assert parse_inspection_highlight("Inspected") == {"inspectionNumber": "", "notes": ""}
    assert parse_inspection_highlight('Inspected:{"inspectionNumber":"","notes":"STA 12+50"}') == {
        "inspectionNumber": "",
        "notes": "STA 12+50",
    }
    assert parse_inspection_highlight("Inspected:not-json") is None
    assert parse_inspection_highlight("Some other markup") is None
    assert parse_app_highlight_label("Inspected") is None
    assert parse_app_highlight_label('Inspected:{"inspectionNumber":"","notes":"x"}') is None


def test_unnumbered_highlights_link_through_anchor_bridge(db_session, monkeypatch):
    async def _no_tiebreaker(highlight, candidates):
        return None

    monkeypatch.setattr(bridge_module, "_openai_anchor_tiebreaker", _no_tiebreaker)

    target = ProcoreAccountInspection(
        company_id=1,
        procore_project_id="555",
        procore_project_name="Demo Plaza B",
        procore_inspection_id="9001",
        inspection_number="INSP-204",
        name="Sanitary Sewer Backfill STA 12+50",
        inspection_type="Plumbing",
        procore_url="https://app.procore.com/555/project/checklists/lists/9001",
        raw_json={"trade": {"name": "Plumbing"}},
    )
    distractor = ProcoreAccountInspection(
        company_id=1,
        procore_project_id="555",
        procore_project_name="Demo Plaza B",
        procore_inspection_id="9002",
        inspection_number="INSP-205",
        name="Electrical Panel Rough-In Level 1 South",
        inspection_type="Electrical",
        procore_url="https://app.procore.com/555/project/checklists/lists/9002",
        raw_json={},
    )
    with_anchors = DrawingMarkup(
        drawing_id=10,
        page=1,
        kind="polyline",
        points_json=[[0.2, 0.3], [0.25, 0.35]],
        label='Inspected:{"inspectionNumber":"","notes":"Backfill verified at STA 12+50"}',
        inspection_type="Plumbing",
        status="Passed",
        color="#22C55E",
        created_by="inspector",
    )
    legacy = DrawingMarkup(
        drawing_id=10,
        page=1,
        kind="polyline",
        points_json=[[0.6, 0.6], [0.7, 0.7]],
        label="Inspected",
        status="Passed",
        color="#22C55E",
        created_by="inspector",
    )
    db_session.add_all([target, distractor, with_anchors, legacy])
    db_session.commit()

    summary = asyncio.run(reconcile_company_inspection_links(db_session, company_id=1))
    assert summary == {"total": 2, "matched": 1, "unmatched": 1}

    matched = db_session.query(InspectionProcoreLink).filter_by(markup_id=with_anchors.id).one()
    assert matched.match_status == "matched"
    assert matched.match_method == "anchor_bridge"
    assert matched.procore_inspection_id == "9001"
    assert matched.procore_url == "https://app.procore.com/555/project/checklists/lists/9001"
    assert matched.app_inspection_number == f"markup-{with_anchors.id}"
    assert "12+50" in (matched.match_reason or "")

    unmatched = db_session.query(InspectionProcoreLink).filter_by(markup_id=legacy.id).one()
    assert unmatched.match_status == "unmatched"
    assert unmatched.procore_url is None
    assert unmatched.app_inspection_number == f"markup-{legacy.id}"
