"""Schema constraints for drawing-page inspection type layers."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from models.base import Base
from models.drawing_inspection_layer import (
    DRAWING_INSPECTION_TYPES,
    DrawingInspectionLayer,
)
from models.drawing_markup import DrawingMarkup
from models.inspection_run import InspectionRun
from models.models import Company, Drawing, EvidenceRecord, Project, User
from models.offline_sync import InspectionMarkupEvent, RegisteredDevice


def _engine():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine


@pytest.fixture()
def session():
    engine = _engine()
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
    db.add(Project(id=1, company_id=1, name="P1", procore_project_id="pp-1"))
    db.add(Project(id=2, company_id=1, name="P2", procore_project_id="pp-2"))
    db.add(Drawing(id=10, project_id=1, source="upload", name="A.pdf"))
    db.add(Drawing(id=11, project_id=1, source="upload", name="B.pdf"))
    db.add(Drawing(id=20, project_id=2, source="upload", name="C.pdf"))
    db.add(InspectionRun(id=41, project_id=1, master_drawing_id=10, status="queued"))
    db.commit()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


def _layer(session, *, project_id=1, drawing_id=10, inspection_type="Plumbing"):
    row = DrawingInspectionLayer(
        project_id=project_id,
        drawing_id=drawing_id,
        inspection_type=inspection_type,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def test_create_all_registers_layer_table_and_event_column():
    engine = _engine()
    Base.metadata.create_all(
        engine,
        tables=[
            User.__table__,
            Company.__table__,
            Project.__table__,
            Drawing.__table__,
            EvidenceRecord.__table__,
            InspectionRun.__table__,
            DrawingInspectionLayer.__table__,
            DrawingMarkup.__table__,
            RegisteredDevice.__table__,
            InspectionMarkupEvent.__table__,
        ],
    )
    inspector = inspect(engine)
    assert inspector.has_table("drawing_inspection_layers")
    markup_cols = {col["name"] for col in inspector.get_columns("drawing_markups")}
    event_cols = {col["name"] for col in inspector.get_columns("inspection_markup_events")}
    assert "inspection_layer_id" in markup_cols
    assert "inspection_layer_id" in event_cols
    engine.dispose()


def test_catalog_accepts_canonical_types_and_rejects_unknown(session):
    for name in DRAWING_INSPECTION_TYPES:
        session.add(
            DrawingInspectionLayer(
                project_id=1,
                drawing_id=10,
                inspection_type=name,
            )
        )
    session.commit()
    session.add(
        DrawingInspectionLayer(
            project_id=1,
            drawing_id=10,
            inspection_type="Final",
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_one_layer_per_project_drawing_and_type(session):
    _layer(session, inspection_type="Electrical")
    session.add(
        DrawingInspectionLayer(
            project_id=1,
            drawing_id=10,
            inspection_type="Electrical",
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
    other_type = _layer(session, inspection_type="Plumbing")
    other_drawing = _layer(session, drawing_id=11, inspection_type="Electrical")
    assert other_type.id != other_drawing.id


def test_layer_rejects_drawing_from_another_project(session):
    session.add(
        DrawingInspectionLayer(
            project_id=1,
            drawing_id=20,
            inspection_type="Civil",
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_live_highlight_scope_check(session):
    layer = _layer(session)
    layered = DrawingMarkup(
        drawing_id=10,
        page=1,
        kind="polyline",
        points_json=[[0.1, 0.1], [0.2, 0.2]],
        created_by="tester",
        is_inspection_highlight=True,
        inspection_layer_id=layer.id,
        inspection_type="Plumbing",
        inspection_run_id=41,
    )
    legacy = DrawingMarkup(
        drawing_id=10,
        page=1,
        kind="polyline",
        points_json=[[0.2, 0.2], [0.3, 0.3]],
        created_by="tester",
        is_inspection_highlight=True,
        inspection_run_id=41,
    )
    session.add_all([layered, legacy])
    session.commit()

    session.add(
        DrawingMarkup(
            drawing_id=10,
            page=1,
            kind="polyline",
            points_json=[[0.3, 0.3], [0.4, 0.4]],
            created_by="tester",
            is_inspection_highlight=True,
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    session.add(
        DrawingMarkup(
            drawing_id=10,
            page=1,
            kind="rect",
            points_json=[[0.1, 0.1], [0.2, 0.2]],
            created_by="tester",
            is_inspection_highlight=False,
            inspection_layer_id=layer.id,
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_highlight_layer_must_match_drawing(session):
    layer = _layer(session, drawing_id=11, inspection_type="Civil")
    session.add(
        DrawingMarkup(
            drawing_id=10,
            page=1,
            kind="polyline",
            points_json=[[0.1, 0.1], [0.2, 0.2]],
            created_by="tester",
            is_inspection_highlight=True,
            inspection_layer_id=layer.id,
            inspection_type="Civil",
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_soft_deleted_highlight_may_lose_layer_and_run(session):
    row = DrawingMarkup(
        drawing_id=10,
        page=1,
        kind="polyline",
        points_json=[[0.1, 0.1], [0.2, 0.2]],
        created_by="tester",
        is_inspection_highlight=True,
        inspection_run_id=41,
        deleted_at=datetime.now(timezone.utc),
    )
    session.add(row)
    session.commit()
    row.inspection_run_id = None
    session.commit()
    session.refresh(row)
    assert row.inspection_layer_id is None
    assert row.inspection_run_id is None


def test_layer_delete_restricted_while_highlight_references_it(session):
    layer = _layer(session)
    session.add(
        DrawingMarkup(
            drawing_id=10,
            page=1,
            kind="polyline",
            points_json=[[0.1, 0.1], [0.2, 0.2]],
            created_by="tester",
            is_inspection_highlight=True,
            inspection_layer_id=layer.id,
            inspection_type="Plumbing",
        )
    )
    session.commit()
    session.delete(layer)
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_event_model_exposes_nullable_layer_id():
    assert "inspection_layer_id" in InspectionMarkupEvent.__table__.c
    assert InspectionMarkupEvent.__table__.c.inspection_layer_id.nullable is True


def test_sqlite_pragma_foreign_keys_are_on(session):
    enabled = session.execute(text("PRAGMA foreign_keys")).scalar()
    assert enabled == 1
