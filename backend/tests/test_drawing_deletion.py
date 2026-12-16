"""Hard delete removes the drawing, its evidence link, and only files under the upload root."""

from typing import cast

from sqlalchemy.orm import Session

from errors import DrawingNotFound
from models.models import Drawing, EvidenceDrawingLink, EvidenceRecord, Project
from services.drawing_deletion import delete_drawing_hard, get_drawing_deletion_impact
from services.drawing_store import create_drawing
from services.storage import UPLOAD_ROOT, StorageService


def test_hard_delete_removes_the_row_link_and_upload_file(
    db_session: Session, project: Project
) -> None:
    pid = cast(int, project.id)
    key = f"drawings/test-deletion/{pid}/master.pdf"
    drawing = create_drawing(
        db_session,
        pid,
        source="upload",
        name="master.pdf",
        storage_key=key,
        content_type="application/pdf",
    )
    did = cast(int, drawing.id)
    local_file = UPLOAD_ROOT / key
    local_file.parent.mkdir(parents=True, exist_ok=True)
    local_file.write_bytes(b"pdf")

    evidence = EvidenceRecord(project_id=pid, type="spec", title="Spec", status="new")
    db_session.add(evidence)
    db_session.commit()
    db_session.refresh(evidence)
    db_session.add(
        EvidenceDrawingLink(
            project_id=pid,
            evidence_id=cast(int, evidence.id),
            drawing_id=did,
        )
    )
    db_session.commit()

    impact = get_drawing_deletion_impact(db_session, pid, did)
    assert impact.evidence_links_count == 1

    delete_drawing_hard(db_session, pid, did)
    db_session.expire_all()
    assert db_session.query(Drawing).filter(Drawing.id == did).first() is None
    assert (
        db_session.query(EvidenceDrawingLink)
        .filter(EvidenceDrawingLink.drawing_id == did)
        .count()
        == 0
    )
    assert not local_file.exists()
    db_session.refresh(project)
    assert project.master_drawing_id is None

    try:
        StorageService(db_session).delete_drawing_hard(pid, did)
    except DrawingNotFound as exc:
        assert exc.details == {"drawing_id": did, "project_id": pid}
    else:
        raise AssertionError("deleting a missing drawing should raise")
