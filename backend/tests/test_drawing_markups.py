import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import database
from api.routes import drawing_markups as routes
from api.error_handlers import register_error_handlers
from models.drawing_inspection_layer import DrawingInspectionLayer
from models.drawing_markup import DrawingMarkup
from models.inspection_run import InspectionRun
from models.models import Company, Drawing, EvidenceRecord, Project
from services import drawing_markups as svc


@pytest.fixture()
def client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Session = sessionmaker(bind=engine)
    database.Base.metadata.create_all(
        engine,
        tables=[
            Company.__table__,
            Project.__table__,
            Drawing.__table__,
            EvidenceRecord.__table__,
            InspectionRun.__table__,
            DrawingInspectionLayer.__table__,
            DrawingMarkup.__table__,
        ],
    )
    def _override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    s = Session()
    s.add(Company(id=1, name="Co", procore_company_id="co-markups"))
    s.add(Project(id=1, company_id=1, procore_project_id="1348", name="Markups"))
    s.add(Drawing(id=1722, project_id=1, source="upload", name="Master.pdf"))
    s.add(Drawing(id=1723, project_id=1, source="upload", name="Other.pdf"))
    s.add(InspectionRun(id=41, project_id=1, master_drawing_id=1722, status="queued"))
    s.add(InspectionRun(id=42, project_id=1, master_drawing_id=1722, status="queued"))
    s.add(InspectionRun(id=43, project_id=1, master_drawing_id=1723, status="queued"))
    s.commit()
    s.close()
    assert routes.get_db is database.get_db
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[database.get_db] = _override_db
    register_error_handlers(app)
    test_client = TestClient(app)
    test_client.session_factory = Session  # type: ignore[attr-defined]
    return test_client


BODY = {"kind": "polyline", "points": [[0.26, 0.79], [0.35, 0.81]], "inspection_type": "underground piping", "status": "open"}


def test_create_list_roundtrip_and_vocabulary_is_canonical(client):
    r = client.post("/api/drawings/1722/markups", json=BODY, headers={"X-Procore-User": "Dom"})
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["inspectionType"] == "Underground Piping" and out["status"] == "Open" and out["createdBy"] == "Dom"
    rows = client.get("/api/drawings/1722/markups", params={"inspection_type": "Underground Piping"}).json()
    assert [x["id"] for x in rows] == [out["id"]]
    assert client.get("/api/drawings/1722/markups", params={"inspection_type": "Final"}).json() == []


@pytest.mark.parametrize(
    "patch",
    [
        {"kind": "polyline", "points": [[0.1, 0.1]]},
        {"kind": "polyline", "points": [[0.1, 0.1], [0.2, 1.4]]},
        {"kind": "arrow", "points": [[0.1, 0.1], [0.2, 0.2], [0.3, 0.3]]},
        {"kind": "text", "points": [[0.1, 0.1]]},
        {"kind": "blob", "points": [[0.1, 0.1], [0.2, 0.2]]},
        {"kind": "rect", "points": [[0.1, 0.1], [0.2, 0.2]], "status": "Maybe"},
        {"kind": "rect", "points": [[0.1, 0.1], [0.2, 0.2]], "color": "red"},
    ],
)
def test_bad_input_is_rejected(client, patch):
    assert client.post("/api/drawings/1722/markups", json=patch).status_code == 422


def test_unknown_drawing_and_unknown_markup(client):
    assert client.post("/api/drawings/9/markups", json=BODY).status_code == 404
    assert client.patch("/api/markups/99", json={"label": "x"}).status_code == 404
    assert client.delete("/api/markups/99").status_code == 404


def test_patch_validates_against_the_stored_kind_and_rejects_extras(client):
    mid = client.post("/api/drawings/1722/markups", json=BODY).json()["id"]
    ok = client.patch(f"/api/markups/{mid}", json={"status": "Closed", "points": [[0.3, 0.3], [0.4, 0.4], [0.5, 0.5]]})
    assert ok.status_code == 200 and ok.json()["status"] == "Closed" and len(ok.json()["points"]) == 3
    assert client.patch(f"/api/markups/{mid}", json={"points": [[0.3, 0.3]]}).status_code == 422
    assert client.patch(f"/api/markups/{mid}", json={"kind": "cloud"}).status_code == 422


def test_delete_is_soft_and_summary_counts_live_rows(client):
    a = client.post("/api/drawings/1722/markups", json=BODY).json()["id"]
    client.post("/api/drawings/1722/markups", json={**BODY, "status": "Closed"})
    client.post("/api/drawings/1722/markups", json={**BODY, "page": 2})
    assert client.delete(f"/api/markups/{a}").status_code == 204
    assert client.get("/api/drawings/1722/markups").json().__len__() == 2
    assert client.delete(f"/api/markups/{a}").status_code == 404
    s = client.get("/api/drawings/1722/markups/summary", params={"page": 1}).json()
    assert s == [{"inspection_type": "Underground Piping", "status": "Closed", "count": 1}]


def test_service_rejects_non_numbers_and_nan():
    with pytest.raises(svc.MarkupError):
        svc.clean_points("polyline", [[0, 0], ["a", 1]])
    with pytest.raises(svc.MarkupError):
        svc.clean_points("polyline", [[0, 0], [float("nan"), 0.5]])


HIGHLIGHT = {
    "kind": "polyline",
    "points": [[0.2, 0.2], [0.4, 0.4]],
    "label": "Inspected",
    "status": "Passed",
    "inspection_type": "Civil",
    "is_inspection_highlight": True,
}


def test_list_returns_highlights_only_for_the_requested_type(client):
    plain = client.post("/api/drawings/1722/markups", json=BODY).json()
    first = client.post(
        "/api/drawings/1722/markups",
        json={**HIGHLIGHT, "inspection_run_id": 41},
    )
    second = client.post(
        "/api/drawings/1722/markups",
        json={
            **HIGHLIGHT,
            "inspection_type": "Plumbing",
            "label": "Inspected:{\"inspectionNumber\":\"42\",\"notes\":\"b\"}",
        },
    )
    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    omitted = client.get("/api/drawings/1722/markups").json()
    assert [row["id"] for row in omitted] == [plain["id"]]
    scoped = client.get("/api/drawings/1722/markups", params={"inspection_type": "Civil"}).json()
    assert {row["id"] for row in scoped} == {plain["id"], first.json()["id"]}
    hyphen = client.get(
        "/api/drawings/1722/markups", params={"inspection_type": "mechanical-wet"}
    ).json()
    assert [row["id"] for row in hyphen] == [plain["id"]]


def test_highlight_create_requires_catalog_type_and_rejects_foreign_runs(client):
    missing = client.post("/api/drawings/1722/markups", json={**HIGHLIGHT, "inspection_type": None})
    assert missing.status_code == 422
    vocab_only = client.post(
        "/api/drawings/1722/markups",
        json={**HIGHLIGHT, "inspection_type": "Final"},
    )
    assert vocab_only.status_code == 422
    without_run = client.post("/api/drawings/1722/markups", json=HIGHLIGHT)
    assert without_run.status_code == 201, without_run.text
    assert without_run.json()["inspectionType"] == "Civil"
    assert without_run.json()["inspectionLayerId"] is not None
    assert without_run.json()["inspectionRunId"] is None
    cross = client.post(
        "/api/drawings/1722/markups",
        json={**HIGHLIGHT, "inspection_run_id": 43},
    )
    assert cross.status_code == 422
    unknown = client.post(
        "/api/drawings/1722/markups",
        json={**HIGHLIGHT, "inspection_run_id": 999},
    )
    assert unknown.status_code == 404
    non_highlight = client.post(
        "/api/drawings/1722/markups",
        json={**BODY, "inspection_run_id": 41},
    )
    assert non_highlight.status_code == 422


def test_highlight_mutations_are_scoped_to_the_row_type(client):
    created = client.post(
        "/api/drawings/1722/markups",
        json={**HIGHLIGHT, "inspection_run_id": 41},
    ).json()
    mid = created["id"]
    assert created["isInspectionHighlight"] is True
    assert created["inspectionRunId"] == 41
    assert created["inspectionLayerId"] is not None
    assert client.patch(f"/api/markups/{mid}", json={"status": "Failed"}).status_code == 422
    assert (
        client.patch(
            f"/api/markups/{mid}",
            params={"inspection_type": "Plumbing"},
            json={"status": "Failed"},
        ).status_code
        == 422
    )
    ok = client.patch(
        f"/api/markups/{mid}",
        params={"inspection_type": "Civil"},
        json={"status": "Failed"},
    )
    assert ok.status_code == 200 and ok.json()["status"] == "Failed"
    pieces = client.put(
        f"/api/markups/{mid}/pieces",
        params={"inspection_type": "civil"},
        json={"pieces": [[[0.2, 0.2], [0.3, 0.3]], [[0.35, 0.35], [0.4, 0.4]]]},
    )
    assert pieces.status_code == 200
    assert all(
        row["inspectionType"] == "Civil"
        and row["inspectionLayerId"] == created["inspectionLayerId"]
        and row["isInspectionHighlight"] is True
        for row in pieces.json()
    )
    assert client.delete(f"/api/markups/{mid}", params={"inspection_type": "Plumbing"}).status_code == 422
    live_id = pieces.json()[0]["id"]
    assert client.delete(f"/api/markups/{live_id}", params={"inspection_type": "Civil"}).status_code == 204


def _insert_unmapped_legacy(client, *, run_id: int, drawing_id: int = 1722) -> int:
    session = client.session_factory()
    row = DrawingMarkup(
        drawing_id=drawing_id,
        page=1,
        kind="polyline",
        points_json=[[0.1, 0.1], [0.2, 0.2]],
        label="Inspected",
        status="Passed",
        created_by="legacy",
        inspection_run_id=run_id,
        is_inspection_highlight=True,
    )
    session.add(row)
    session.commit()
    markup_id = int(row.id)
    session.close()
    return markup_id


def test_type_scoped_list_excludes_unmapped_legacy_and_other_types(client):
    plain = client.post("/api/drawings/1722/markups", json=BODY).json()
    civil = client.post("/api/drawings/1722/markups", json=HIGHLIGHT).json()
    plumbing = client.post(
        "/api/drawings/1722/markups",
        json={**HIGHLIGHT, "inspection_type": "Plumbing"},
    ).json()
    legacy_id = _insert_unmapped_legacy(client, run_id=41)

    civil_rows = client.get("/api/drawings/1722/markups", params={"inspection_type": "Civil"}).json()
    assert {row["id"] for row in civil_rows} == {plain["id"], civil["id"]}
    plumbing_rows = client.get(
        "/api/drawings/1722/markups", params={"inspection_type": "Plumbing"}
    ).json()
    assert {row["id"] for row in plumbing_rows} == {plain["id"], plumbing["id"]}
    assert legacy_id not in {row["id"] for row in civil_rows}
    assert plumbing["id"] not in {row["id"] for row in civil_rows}


def test_unmapped_legacy_list_requires_matching_run_and_stays_read_only(client):
    plain = client.post("/api/drawings/1722/markups", json=BODY).json()
    legacy_id = _insert_unmapped_legacy(client, run_id=41)
    other_legacy = _insert_unmapped_legacy(client, run_id=42)

    omitted = client.get("/api/drawings/1722/markups").json()
    assert [row["id"] for row in omitted] == [plain["id"]]

    scoped = client.get("/api/drawings/1722/markups", params={"inspection_run_id": 41}).json()
    assert {row["id"] for row in scoped} == {plain["id"], legacy_id}
    assert other_legacy not in {row["id"] for row in scoped}

    foreign = client.get("/api/drawings/1722/markups", params={"inspection_run_id": 43}).json()
    assert [row["id"] for row in foreign] == [plain["id"]]

    assert (
        client.patch(
            f"/api/markups/{legacy_id}",
            params={"inspection_type": "Civil", "inspection_run_id": 41},
            json={"status": "Failed"},
        ).status_code
        == 422
    )
    assert (
        client.delete(
            f"/api/markups/{legacy_id}",
            params={"inspection_run_id": 41},
        ).status_code
        == 422
    )


def test_fire_protection_list_keeps_ordinary_markups(client):
    plain = client.post("/api/drawings/1722/markups", json=BODY).json()
    highlight = client.post(
        "/api/drawings/1722/markups",
        json={**HIGHLIGHT, "inspection_type": "Fire Protection"},
    ).json()
    rows = client.get(
        "/api/drawings/1722/markups", params={"inspection_type": "Fire Protection"}
    ).json()
    assert {row["id"] for row in rows} == {plain["id"], highlight["id"]}
    summary = client.get(
        "/api/drawings/1722/markups/summary",
        params={"inspection_type": "Fire Protection"},
    ).json()
    assert any(row["inspection_type"] == "Underground Piping" for row in summary)


def test_layered_erase_and_delete_ignore_mismatched_provenance_run(client):
    created = client.post(
        "/api/drawings/1722/markups",
        json={**HIGHLIGHT, "inspection_run_id": 41},
    ).json()
    mid = created["id"]
    pieces = client.put(
        f"/api/markups/{mid}/pieces",
        params={"inspection_type": "Civil", "inspection_run_id": 42},
        json={"pieces": [[[0.2, 0.2], [0.3, 0.3]], [[0.35, 0.35], [0.4, 0.4]]]},
    )
    assert pieces.status_code == 200, pieces.text
    live_id = pieces.json()[0]["id"]
    deleted = client.delete(
        f"/api/markups/{live_id}",
        params={"inspection_type": "Civil", "inspection_run_id": 42},
    )
    assert deleted.status_code == 204
    missing_run = client.delete(
        f"/api/markups/{pieces.json()[1]['id']}",
        params={"inspection_type": "Civil"},
    )
    assert missing_run.status_code == 204
    wrong_type = client.post(
        "/api/drawings/1722/markups",
        json={**HIGHLIGHT, "inspection_type": "Electrical"},
    ).json()
    assert (
        client.delete(
            f"/api/markups/{wrong_type['id']}",
            params={"inspection_type": "Civil", "inspection_run_id": 41},
        ).status_code
        == 422
    )
