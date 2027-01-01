"""Tests for dynamic Procore URLs, Cross-System RAG pipeline, Discrepancy Agent, and routes."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
import os
import sys
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

from database import Base  # noqa: E402
from models.drawing_inspection_layer import DrawingInspectionLayer  # noqa: E402
from models.drawing_markup import DrawingMarkup  # noqa: E402
from models.inspection_discrepancy import InspectionDiscrepancy  # noqa: E402
from models.models import Company, Drawing, JobQueue, ProcoreConnection, Project, User  # noqa: E402
from models.procore_inspection_link import (  # noqa: E402
    InspectionProcoreLink,
    ProcoreAccountInspection,
)
from models.rag_document import RagDocument  # noqa: E402
from ai.agents.discrepancy_agent import (  # noqa: E402
    classify_procore_inspection_outcome,
    run_discrepancy_agent_for_company,
)
from ai.agents.procore_inspection_agent import (  # noqa: E402
    build_procore_inspection_url,
    run_procore_inspection_agent_sync,
)
from ai.rag.procore_asbuilt_rag import (  # noqa: E402
    extract_procore_as_built_required,
    retrieve_rag_context,
    upsert_rag_document,
)
from api.routes.procore_inspection_links import get_db as route_get_db  # noqa: E402
from main import app  # noqa: E402


def _make_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(
        bind=engine,
        tables=[
            User.__table__,
            Company.__table__,
            ProcoreConnection.__table__,
            Project.__table__,
            Drawing.__table__,
            DrawingInspectionLayer.__table__,
            DrawingMarkup.__table__,
            ProcoreAccountInspection.__table__,
            InspectionProcoreLink.__table__,
            RagDocument.__table__,
            InspectionDiscrepancy.__table__,
            JobQueue.__table__,
        ],
    )
    return sessionmaker(bind=engine, autocommit=False, autoflush=False)()


class _FakeProcoreClient:
    def __init__(self, projects: list[dict[str, Any]], checklists: dict[str, list[dict[str, Any]]]):
        self._projects = projects
        self._checklists = checklists

    async def get_projects(self, company_id=None):
        return self._projects

    async def get_checklist_lists(self, project_id: str, company_id=None):
        return self._checklists.get(str(project_id), [])


def _seed_workspace(db):
    user = User(id=1, email="inspector@example.com")
    company = Company(id=1, name="Gaia Builders", procore_company_id="9871")
    project = Project(
        id=10,
        company_id=1,
        procore_project_id="1501853",
        name="Jefferson Hall Utilities",
    )
    drawing = Drawing(
        id=100,
        project_id=10,
        source="procore",
        name="M-101 Jefferson Hall Heat Trace",
    )
    conn = ProcoreConnection(
        id=1,
        company_id=1,
        procore_user_id="pc-user-1",
        access_token="tok",
        refresh_token="ref",
        token_expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        is_active=True,
    )
    db.add_all([user, company, project, drawing, conn])
    db.commit()
    return company, project, drawing


def test_dynamic_procore_urls_vary_by_api_url_and_inspection_tool():
    # 1. Explicit API URL takes top priority
    assert (
        build_procore_inspection_url(
            "1501853",
            "28135280",
            {"web_url": "https://app.procore.com/custom/path/inspections/28135280"},
            procore_company_id="9871",
        )
        == "https://app.procore.com/custom/path/inspections/28135280"
    )

    # 2. Quality inspection dynamically uses /tools/inspections/quality/{id}
    assert (
        build_procore_inspection_url(
            "1501853",
            "28135280",
            {"inspection_type": {"name": "Pressure Test"}},
            procore_company_id="9871",
        )
        == "https://app.procore.com/webclients/host/companies/9871/projects/1501853/tools/inspections/quality/28135280"
    )

    # 3. Safety inspection dynamically uses /tools/inspections/safety/{id}
    assert (
        build_procore_inspection_url(
            "1501853",
            "999001",
            {"inspection_type": {"name": "Safety Audit"}},
            procore_company_id="9871",
        )
        == "https://app.procore.com/webclients/host/companies/9871/projects/1501853/tools/inspections/safety/999001"
    )

    # 4. Custom tool slug from Procore payload
    assert (
        build_procore_inspection_url(
            "1501853",
            "777",
            {"tool_slug": "commissioning"},
            procore_company_id="9871",
        )
        == "https://app.procore.com/webclients/host/companies/9871/projects/1501853/tools/inspections/commissioning/777"
    )

    # 5. Fallback when company_id is absent
    assert (
        build_procore_inspection_url("1501853", "28135280", {})
        == "https://app.procore.com/1501853/project/checklists/lists/28135280"
    )


def test_rag_disambiguates_duplicate_number_1_and_caches_embeddings():
    db = _make_session()
    _seed_workspace(db)

    # Highlight for #1 specifically about Jefferson Hall electric heat trace
    markup = DrawingMarkup(
        id=501,
        drawing_id=100,
        page=1,
        kind="polyline",
        points_json=[[0.1, 0.2], [0.5, 0.2]],
        label='Inspected:{"inspectionNumber":"1","notes":"Jefferson Hall electric heat trace make up water pressure test"}',
        status="Passed",
        color="#22C55E",
    )
    db.add(markup)
    db.commit()

    # Two different Procore inspections both numbered #1!
    fake_client = _FakeProcoreClient(
        projects=[{"id": "1501853", "name": "Jefferson Hall Utilities"}],
        checklists={
            "1501853": [
                {
                    "id": "28135280",
                    "number": "1",
                    "name": "Electric Heat Trace Test to Make Up Water #1",
                    "status": "Closed",
                    "inspection_type": {"name": "Pressure Test"},
                    "trade": {"name": "22-Plumbing"},
                    "location": {"node_name": "Exterior Site > Existing > Jefferson Hall"},
                    "description": "Heat trace pressure test on make up water line",
                    "custom_fields": {
                        "document_as_built_required": {"value": "Yes"},
                    },
                    "attachments": [
                        {
                            "id": "att-1",
                            "filename": "CALVTT heat trace inspection at Jefferson.pdf",
                            "extracted_text": "CALVTT electric heat trace passed at Jefferson Hall.",
                        }
                    ],
                },
                {
                    "id": "28139999",
                    "number": "1",
                    "name": "Concrete Footing Pour #1",
                    "status": "Closed",
                    "inspection_type": {"name": "Structural"},
                    "trade": {"name": "03-Concrete"},
                    "location": {"node_name": "North Wing > Foundation"},
                    "description": "Slab footing concrete slump and rebar verification",
                },
            ]
        },
    )

    embed_calls: list[str] = []

    async def fake_embed(text: str):
        embed_calls.append(text)
        # Simple deterministic 2-dim vector: [heat_trace_signal, concrete_signal]
        lower = text.lower()
        return [
            1.0 if ("heat trace" in lower or "jefferson" in lower) else 0.0,
            1.0 if ("concrete" in lower or "footing" in lower) else 0.0,
        ]

    summary = asyncio.run(
        run_procore_inspection_agent_sync(
            db,
            company_id=1,
            user_id="pc-user-1",
            procore_company_id="9871",
            client=fake_client,
            embed_fn=fake_embed,
        )
    )

    assert summary["inspections_synced"] == 2
    assert summary["links_matched"] == 1
    assert summary["rag_documents_indexed"] >= 3  # 2 inspections + 1 attachment

    link = db.query(InspectionProcoreLink).filter_by(markup_id=501).one()
    assert link.match_status == "matched"
    assert link.procore_inspection_id == "28135280"
    assert link.match_method == "rag_disambiguated"
    assert (
        link.procore_url
        == "https://app.procore.com/webclients/host/companies/9871/projects/1501853/tools/inspections/quality/28135280"
    )

    # Cross-system RAG search returns context from BOTH Procore and Procore-Asbuilt!
    hits = asyncio.run(
        retrieve_rag_context(
            db,
            company_id=1,
            query="Jefferson Hall heat trace",
            top_k=5,
            embed_fn=fake_embed,
        )
    )
    sources = {h.doc.source_system for h in hits}
    assert "procore" in sources
    assert "asbuilt" in sources

    # Re-running upsert on unchanged content skips re-embedding thanks to content_hash
    before_calls = len(embed_calls)
    existing_doc = db.query(RagDocument).first()
    assert existing_doc is not None
    asyncio.run(
        upsert_rag_document(
            db,
            company_id=existing_doc.company_id,
            project_id=existing_doc.project_id,
            source_system=existing_doc.source_system,
            entity_type=existing_doc.entity_type,
            entity_id=existing_doc.entity_id,
            title=existing_doc.title,
            inspection_number=existing_doc.inspection_number,
            content=existing_doc.content,
            metadata=existing_doc.metadata_json,
            embed_fn=fake_embed,
        )
    )
    assert len(embed_calls) == before_calls


def test_discrepancy_agent_flags_all_four_types_and_auto_resolves():
    db = _make_session()
    _seed_workspace(db)

    # 1. Status mismatch + notes conflict markup (Asbuilt = Failed, Procore #10 = Closed/Passed)
    m_conflict = DrawingMarkup(
        id=601,
        drawing_id=100,
        page=1,
        kind="polyline",
        points_json=[[0.1, 0.1], [0.2, 0.2]],
        label='Inspected:{"inspectionNumber":"10","notes":"Pipe failed pressure test with leak at elbow"}',
        status="Failed",
        color="#EF4444",
    )
    # 2. Unmatched in Procore markup (#999 does not exist in Procore)
    m_unmatched = DrawingMarkup(
        id=602,
        drawing_id=100,
        page=1,
        kind="polyline",
        points_json=[[0.3, 0.3], [0.4, 0.4]],
        label='Inspected:{"inspectionNumber":"999","notes":"Field check"}',
        status="Passed",
        color="#22C55E",
    )
    db.add_all([m_conflict, m_unmatched])
    db.commit()

    # Procore has #10 (Closed/Passed) AND #20 (Document As-Built Required = Yes, no Asbuilt highlight!)
    fake_client = _FakeProcoreClient(
        projects=[{"id": "1501853", "name": "Jefferson Hall Utilities"}],
        checklists={
            "1501853": [
                {
                    "id": "10010",
                    "number": "10",
                    "name": "Make Up Water Line #10",
                    "status": "Closed",
                    "inspection_type": {"name": "Pressure Test"},
                    "description": "No leaks observed; passed full pressure hold.",
                },
                {
                    "id": "10020",
                    "number": "20",
                    "name": "Underground Sewer Trench #20",
                    "status": "Closed",
                    "custom_fields": {
                        "Document As-Built Required?": "Yes",
                    },
                },
            ]
        },
    )

    async def fake_conflict_checker(app_notes: str, app_status: str, procore_snippets: list[str]):
        if "leak" in app_notes.lower() and any("no leaks" in s.lower() for s in procore_snippets):
            return (
                "Leak finding contradicts Procore notes",
                "Asbuilt notes report a leak at elbow while Procore reports no leaks observed.",
            )
        return None

    result = asyncio.run(
        run_procore_inspection_agent_sync(
            db,
            company_id=1,
            user_id="pc-user-1",
            procore_company_id="9871",
            client=fake_client,
            notes_conflict_checker=fake_conflict_checker,
        )
    )

    assert result["discrepancies_open"] == 4
    open_rows = (
        db.query(InspectionDiscrepancy)
        .filter_by(company_id=1, status="open")
        .all()
    )
    types = {r.discrepancy_type for r in open_rows}
    assert types == {
        "status_mismatch",
        "notes_conflict",
        "unmatched_in_procore",
        "missing_asbuilt",
    }

    # Verify helper detects custom field "Document As-Built Required? = Yes"
    assert extract_procore_as_built_required({"custom_fields": {"Document As-Built Required?": "Yes"}})
    assert not extract_procore_as_built_required({"custom_fields": {"Document As-Built Required?": "No"}})

    # Verify deficient_item_count classifies Procore inspection as Failed
    insp_def = ProcoreAccountInspection(
        company_id=1,
        procore_project_id="1501853",
        procore_inspection_id="def-1",
        status="Open",
        raw_json={"deficient_item_count": 2},
    )
    assert classify_procore_inspection_outcome(insp_def) == "Failed"

    # Now fix m_conflict status -> Passed and clear leak note, re-run Discrepancy Agent -> auto-resolves!
    m_conflict.status = "Passed"
    m_conflict.label = 'Inspected:{"inspectionNumber":"10","notes":"Pressure hold passed clean"}'
    db.commit()

    rerun = asyncio.run(
        run_discrepancy_agent_for_company(
            db,
            company_id=1,
            notes_conflict_checker=fake_conflict_checker,
        )
    )
    assert rerun["resolved"] == 2  # status_mismatch + notes_conflict resolved
    assert rerun["open"] == 2  # unmatched_in_procore + missing_asbuilt still open


def test_discrepancy_and_rag_api_routes():
    db = _make_session()
    _seed_workspace(db)

    disc = InspectionDiscrepancy(
        company_id=1,
        project_id=10,
        drawing_id=100,
        markup_id=601,
        app_inspection_number="10",
        discrepancy_type="status_mismatch",
        severity="high",
        title="Status mismatch for Inspection #10",
        details="Asbuilt says Failed, Procore says Closed.",
        asbuilt_status="Failed",
        procore_status="Closed",
        status="open",
    )
    rag_doc = RagDocument(
        company_id=1,
        project_id=10,
        source_system="procore",
        entity_type="inspection",
        entity_id="28135280",
        title="Electric Heat Trace Test to Make Up Water #1",
        inspection_number="1",
        content="Electric Heat Trace Test to Make Up Water #1 at Jefferson Hall",
        content_hash="abc123",
    )
    db.add_all([disc, rag_doc])
    db.commit()

    def _override_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[route_get_db] = _override_db
    try:
        client = TestClient(app)

        r_draw = client.get("/api/drawings/100/discrepancies")
        assert r_draw.status_code == 200
        assert len(r_draw.json()) == 1
        assert r_draw.json()[0]["discrepancyType"] == "status_mismatch"

        r_proj = client.get("/api/projects/10/discrepancies")
        assert r_proj.status_code == 200
        assert len(r_proj.json()) == 1

        r_rag = client.post(
            "/api/procore/rag/query",
            json={"companyId": 1, "query": "Jefferson Hall heat trace", "topK": 5},
        )
        assert r_rag.status_code == 200
        hits = r_rag.json()
        assert len(hits) == 1
        assert hits[0]["sourceSystem"] == "procore"

        r_res = client.post(f"/api/discrepancies/{disc.id}/resolve")
        assert r_res.status_code == 200
        assert r_res.json()["status"] == "dismissed"

        r_after = client.get("/api/drawings/100/discrepancies")
        assert r_after.status_code == 200
        assert r_after.json() == []
    finally:
        app.dependency_overrides.pop(route_get_db, None)


def test_dismissed_discrepancy_stays_dismissed_across_subsequent_syncs():
    db = _make_session()
    _seed_workspace(db)

    fake_client = _FakeProcoreClient(
        projects=[{"id": "1501853", "name": "Jefferson Hall Utilities"}],
        checklists={
            "1501853": [
                {
                    "id": "10020",
                    "number": "20",
                    "name": "Underground Sewer Trench #20",
                    "status": "Closed",
                    "custom_fields": {"Document As-Built Required?": "Yes"},
                }
            ]
        },
    )

    first = asyncio.run(
        run_procore_inspection_agent_sync(
            db,
            company_id=1,
            user_id="pc-user-1",
            procore_company_id="9871",
            client=fake_client,
        )
    )
    assert first["discrepancies_open"] == 1

    row = db.query(InspectionDiscrepancy).filter_by(company_id=1).one()
    row.status = "dismissed"
    db.commit()

    # Re-running the full sync must NOT recreate or reopen the dismissed discrepancy
    second = asyncio.run(
        run_procore_inspection_agent_sync(
            db,
            company_id=1,
            user_id="pc-user-1",
            procore_company_id="9871",
            client=fake_client,
        )
    )
    assert second["discrepancies_open"] == 0
    rows = db.query(InspectionDiscrepancy).filter_by(company_id=1).all()
    assert len(rows) == 1
    assert rows[0].status == "dismissed"
