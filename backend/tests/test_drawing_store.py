"""Drawing store behavior, isolated from evidence deletion and the rest of StorageService."""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from errors import Conflict, DrawingNotFound
from models.models import Company, Drawing, DrawingRendition, Project, User, UserCompany
from services.drawing_store import (
    create_auxiliary_drawing,
    create_drawing,
    get_drawing_rendition,
    list_drawings,
    list_master_drawings,
    set_drawing_processing_status,
    set_project_master,
    upsert_drawing_rendition,
)
from services.project_store import create_local_project
from services.storage import StorageService


def _session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    from models.base import Base

    Base.metadata.create_all(
        engine,
        tables=[
            Company.__table__,
            User.__table__,
            UserCompany.__table__,
            Project.__table__,
            Drawing.__table__,
            DrawingRendition.__table__,
        ],
    )
    return sessionmaker(bind=engine)()


def test_create_drawing_becomes_master_and_auxiliary_does_not_replace_it():
    db = _session()
    project = create_local_project(db, "Site")
    pid = int(project.id)
    master = create_drawing(
        db,
        pid,
        source="upload",
        name="master.pdf",
        storage_key="drawings/test/master.pdf",
        content_type="application/pdf",
        page_count=2,
    )
    db.refresh(project)
    assert project.master_drawing_id == master.id

    auxiliary = create_auxiliary_drawing(
        db,
        pid,
        source="upload",
        name="install.pdf",
        storage_key="drawings/test/install.pdf",
        content_type="application/pdf",
        original_filename="install.pdf",
    )
    db.refresh(project)
    assert project.master_drawing_id == master.id
    names = [row.name for row in list_drawings(db, pid)]
    assert names[0] == "install.pdf"
    assert auxiliary.id != master.id

    via_service = StorageService(db).get_drawing(pid, int(master.id))
    assert via_service is not None
    assert via_service.name == "master.pdf"


def test_list_master_drawings_omits_inspection_documents():
    db = _session()
    project = create_local_project(db, "Site")
    pid = int(project.id)
    create_drawing(
        db,
        pid,
        source="upload",
        name="master.pdf",
        storage_key="drawings/test/master.pdf",
        content_type="application/pdf",
    )
    create_auxiliary_drawing(
        db,
        pid,
        source="inspection_evidence",
        name="inspection.pdf",
        storage_key="evidence/test/inspection.pdf",
        content_type="application/pdf",
        original_filename="inspection.pdf",
    )
    create_auxiliary_drawing(
        db,
        pid,
        source="linked_evidence",
        name="linked.pdf",
        storage_key="drawings/test/linked.pdf",
        content_type="application/pdf",
        original_filename="linked.pdf",
    )
    assert [row.name for row in list_master_drawings(db, pid)] == ["master.pdf"]
    assert {row.name for row in list_drawings(db, pid)} == {
        "master.pdf",
        "inspection.pdf",
        "linked.pdf",
    }


def test_master_must_belong_to_the_project():
    db = _session()
    first = create_local_project(db, "One")
    second = create_local_project(db, "Two")
    other = create_drawing(
        db,
        int(second.id),
        source="upload",
        name="other.pdf",
        storage_key="drawings/test/other.pdf",
        content_type="application/pdf",
    )
    try:
        set_project_master(db, int(first.id), int(other.id))
    except Conflict as exc:
        assert exc.details == {"drawing_id": int(other.id), "project_id": int(first.id)}
    else:
        raise AssertionError("a drawing from another project must not become master")
    db.refresh(first)
    assert first.master_drawing_id is None


def test_processing_status_and_rendition_upsert_are_stable():
    db = _session()
    project = create_local_project(db, "Site")
    drawing = create_drawing(
        db,
        int(project.id),
        source="upload",
        name="sheet.pdf",
        storage_key="drawings/test/sheet.pdf",
        content_type="application/pdf",
    )
    updated = set_drawing_processing_status(db, int(drawing.id), "ready", page_count=3)
    assert updated.processing_status == "ready"
    assert updated.page_count == 3

    first = upsert_drawing_rendition(
        db, int(drawing.id), 1, "drawings/rendered/page-1.png", "image/png", 800, 600, 100
    )
    second = upsert_drawing_rendition(
        db, int(drawing.id), 1, "drawings/rendered/page-1b.png", "image/png", 900, 700, 120
    )
    assert first.id == second.id
    ready = get_drawing_rendition(db, int(drawing.id), 1)
    assert ready is not None
    assert ready.image_storage_key == "drawings/rendered/page-1b.png"
    failed = upsert_drawing_rendition(
        db,
        int(drawing.id),
        1,
        "drawings/rendered/page-1b.png",
        "image/png",
        900,
        700,
        120,
        render_status="failed",
        error_message="render failed",
    )
    assert failed.id == first.id
    assert get_drawing_rendition(db, int(drawing.id), 1) is None

    try:
        set_drawing_processing_status(db, 999999, "ready")
    except DrawingNotFound:
        pass
    else:
        raise AssertionError("missing drawing should raise")
