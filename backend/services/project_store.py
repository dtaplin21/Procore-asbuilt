"""Project, local-company, and project-job queries.

StorageService delegates here so callers keep working while projects stop
sharing one class with drawings, evidence, and inspections.
"""

from __future__ import annotations

import uuid
from typing import List, Optional, cast

from sqlalchemy import distinct, func
from sqlalchemy.orm import Session

from models.models import Company, Drawing, InspectionRun, JobQueue, Project, User, UserCompany

LOCAL_COMPANY_PROCORE_ID = "local"
LOCAL_USER_EMAIL = "local@localhost"


def _errors():
    import errors

    return errors


def get_projects(
    db: Session,
    company_id: Optional[int] = None,
    *,
    limit: int = 50,
    offset: int = 0,
    company_ids: Optional[List[int]] = None,
) -> tuple[List[Project], int]:
    q = db.query(Project)
    if company_id is not None:
        q = q.filter(Project.company_id == company_id)
    if company_ids is not None:
        if not company_ids:
            return [], 0
        q = q.filter(Project.company_id.in_(company_ids))
    base = q.order_by(Project.name.asc())
    total = base.count()
    items = base.limit(limit).offset(offset).all()
    return items, total


def get_project(db: Session, project_id: int) -> Optional[Project]:
    return db.query(Project).filter(Project.id == project_id).first()


def ensure_local_company(db: Session) -> Company:
    company = (
        db.query(Company)
        .filter(Company.procore_company_id == LOCAL_COMPANY_PROCORE_ID)
        .one_or_none()
    )
    if company is not None:
        return company
    company = Company(name="Local", procore_company_id=LOCAL_COMPANY_PROCORE_ID)
    db.add(company)
    db.flush()
    return company


def ensure_local_user_for_company(db: Session, company_id: int) -> User:
    user = db.query(User).filter(User.email == LOCAL_USER_EMAIL).one_or_none()
    if user is None:
        user = db.query(User).order_by(User.id.asc()).first()
    if user is None:
        user = User(email=LOCAL_USER_EMAIL)
        db.add(user)
        db.flush()
    link = (
        db.query(UserCompany)
        .filter(
            UserCompany.user_id == user.id,
            UserCompany.company_id == company_id,
        )
        .one_or_none()
    )
    if link is None:
        db.add(
            UserCompany(
                user_id=cast(int, user.id),
                company_id=company_id,
                role="admin",
            )
        )
        db.flush()
    return user


def job_user_id_for_project(db: Session, project_id: int) -> int:
    project = get_project(db, project_id)
    if project is None:
        raise _errors().ProjectNotFound(
            f"Project {project_id} not found",
            details={"project_id": project_id},
        )

    membership = (
        db.query(UserCompany)
        .filter(UserCompany.company_id == project.company_id)
        .first()
    )
    if membership is not None:
        return cast(int, membership.user_id)

    user = db.query(User).order_by(User.id.asc()).first()
    if user is None:
        user = ensure_local_user_for_company(db, cast(int, project.company_id))
    return cast(int, user.id)


def create_project_for_company(db: Session, name: str, company_id: int) -> Project:
    cleaned = name.strip()
    if not cleaned:
        raise _errors().BadRequest("Project name is required")
    project = Project(
        company_id=int(company_id),
        name=cleaned,
        procore_project_id=f"local-{uuid.uuid4().hex}",
        status="active",
    )
    db.add(project)
    db.flush()
    db.commit()
    db.refresh(project)
    return project


def create_local_project(db: Session, name: str) -> Project:
    company = ensure_local_company(db)
    project = create_project_for_company(db, name, cast(int, company.id))
    ensure_local_user_for_company(db, cast(int, company.id))
    db.commit()
    db.refresh(project)
    return project


def get_drawing_in_project(db: Session, project_id: int, drawing_id: int) -> Optional[Drawing]:
    return (
        db.query(Drawing)
        .filter(Drawing.project_id == project_id, Drawing.id == drawing_id)
        .first()
    )


def get_project_master_drawing(db: Session, project_id: int) -> Optional[Drawing]:
    project = get_project(db, project_id)
    if project is None:
        return None
    mid = getattr(project, "master_drawing_id", None)
    if mid is None:
        return None
    return get_drawing_in_project(db, project_id, int(mid))


def count_project_master_drawings(db: Session, project_id: int) -> int:
    project = get_project(db, project_id)
    if project is None:
        return 0
    return 1 if getattr(project, "master_drawing_id", None) is not None else 0


def count_drawings_with_inspection_run(
    db: Session,
    project_id: int,
    *,
    master_drawing_id: int | None = None,
) -> int:
    q = db.query(func.count(distinct(InspectionRun.master_drawing_id))).filter(
        InspectionRun.project_id == project_id,
        InspectionRun.status == "complete",
    )
    if master_drawing_id is not None:
        q = q.filter(InspectionRun.master_drawing_id == master_drawing_id)
    return int(q.scalar() or 0)


def get_project_jobs(
    db: Session,
    project_id: int,
    status: Optional[str] = None,
) -> List[JobQueue]:
    q = db.query(JobQueue).filter(JobQueue.project_id == project_id)
    if status == "active":
        q = q.filter(JobQueue.status.in_(["pending", "queued", "running", "processing"]))
    elif status is not None:
        q = q.filter(JobQueue.status == status)
    q = q.order_by(JobQueue.updated_at.desc(), JobQueue.id.desc())
    return q.all()
