"""Find-or-create drawing inspection layers."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from models.base import Base
from models.drawing_inspection_layer import DrawingInspectionLayer
from models.drawing_markup import DrawingMarkup
from models.inspection_run import InspectionRun
from models.models import Company, Drawing, EvidenceRecord, Project
from services.drawing_inspection_layers import find_or_create_layer
from services import drawing_markups as markup_svc


@pytest.fixture()
def session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(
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
    Session = sessionmaker(bind=engine)
    db = Session()
    db.add(Company(id=1, name="Co", procore_company_id="co-layers"))
    db.add(Project(id=1, company_id=1, procore_project_id="p-layers", name="Layers"))
    db.add(Project(id=2, company_id=1, procore_project_id="p-other", name="Other"))
    db.add(Drawing(id=10, project_id=1, source="upload", name="Master.pdf"))
    db.commit()
    try:
        yield db
    finally:
        db.close()


def test_find_or_create_is_idempotent_and_uses_the_drawing_project(session):
    first = find_or_create_layer(session, drawing_id=10, inspection_type="Mechanical-Wet")
    session.commit()
    second = find_or_create_layer(session, drawing_id=10, inspection_type="mechanical wet")
    assert first.id == second.id
    assert first.project_id == 1
    assert first.inspection_type == "Mechanical Wet"
    assert session.query(DrawingInspectionLayer).count() == 1


def test_highlight_create_does_not_insert_inspection_runs(session):
    row = markup_svc.create_markup(
        session,
        drawing_id=10,
        page=1,
        created_by="tester",
        kind="polyline",
        points=[[0.1, 0.1], [0.2, 0.2]],
        inspection_type="Plumbing",
        status="Passed",
        is_inspection_highlight=True,
    )
    assert row.inspection_layer_id is not None
    assert row.inspection_type == "Plumbing"
    assert row.inspection_run_id is None
    assert session.query(InspectionRun).count() == 0
