"""Project store behavior, isolated from the rest of StorageService."""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from errors import BadRequest
from models.models import Company, Drawing, JobQueue, Project, User, UserCompany
from services.project_store import (
    LOCAL_USER_EMAIL,
    count_project_master_drawings,
    create_local_project,
    ensure_local_company,
    get_project_jobs,
    get_project_master_drawing,
    get_projects,
    job_user_id_for_project,
)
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
            JobQueue.__table__,
        ],
    )
    Session = sessionmaker(bind=engine)
    return Session()


def test_create_local_project_reuses_one_local_company_and_strips_the_name():
    db = _session()
    first = create_local_project(db, "  Site A  ")
    second = create_local_project(db, "Site B")
    assert first.name == "Site A"
    assert first.company_id == second.company_id
    assert db.query(Company).count() == 1
    items, total = get_projects(db)
    assert total == 2
    assert [item.name for item in items] == ["Site A", "Site B"]


def test_blank_project_name_is_rejected_and_writes_nothing():
    db = _session()
    try:
        create_local_project(db, "   ")
    except BadRequest as exc:
        assert exc.message == "Project name is required"
    else:
        raise AssertionError("blank name should be rejected")
    assert db.query(Project).count() == 0


def test_job_user_and_master_drawing_follow_the_project():
    db = _session()
    project = create_local_project(db, "Site")
    user_id = job_user_id_for_project(db, int(project.id))
    user = db.get(User, user_id)
    assert user is not None
    assert user.email == LOCAL_USER_EMAIL
    assert get_project_master_drawing(db, int(project.id)) is None
    assert count_project_master_drawings(db, int(project.id)) == 0

    drawing = Drawing(project_id=project.id, source="upload", name="Master.pdf")
    db.add(drawing)
    db.commit()
    db.refresh(drawing)
    project.master_drawing_id = drawing.id
    db.commit()

    master = get_project_master_drawing(db, int(project.id))
    assert master is not None
    assert master.id == drawing.id
    assert count_project_master_drawings(db, int(project.id)) == 1

    db.add(
        JobQueue(
            user_id=user_id,
            company_id=project.company_id,
            project_id=project.id,
            job_type="drawing_render",
            status="pending",
        )
    )
    db.commit()
    active = get_project_jobs(db, int(project.id), "active")
    assert len(active) == 1
    assert active[0].status == "pending"

    same = StorageService(db).get_project(int(project.id))
    assert same is not None
    assert same.id == project.id
    company = ensure_local_company(db)
    assert company.id == project.company_id
