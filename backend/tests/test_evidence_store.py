"""Evidence records: create, list, update, link, delete, and RFI upsert."""

from typing import cast

from sqlalchemy.orm import Session

from models.models import Drawing, EvidenceDrawingLink, EvidenceRecord, Project
from services.drawing_store import create_drawing
from services.evidence_store import (
    create_evidence_record,
    create_manual_evidence_drawing_link,
    delete_evidence_record,
    get_evidence_record,
    list_evidence_drawing_links,
    list_evidence_records,
    relink_evidence_to_drawings,
    update_evidence_record,
    upsert_rfi_evidence_record,
)
from services.storage import StorageService


def test_evidence_record_roundtrip_and_manual_link(
    db_session: Session, project: Project
) -> None:
    pid = cast(int, project.id)
    spec = create_evidence_record(
        db_session,
        pid,
        type="spec",
        title="HVAC spec",
        storage_key=f"evidence/{pid}/hvac.pdf",
        content_type="application/pdf",
        trade="HVAC",
        text_content="See sheet C4.20",
    )
    other = create_evidence_record(
        db_session,
        pid,
        type="inspection_doc",
        title="Field report",
        storage_key=f"evidence/{pid}/field.pdf",
        content_type="application/pdf",
    )
    specs, total = list_evidence_records(db_session, pid, type="spec")
    assert total == 1
    assert specs[0].id == spec.id

    updated = update_evidence_record(db_session, pid, int(spec.id), {"title": "HVAC controls"})
    assert updated is not None
    assert updated.title == "HVAC controls"
    assert update_evidence_record(db_session, pid, 999999, {"title": "missing"}) is None

    drawing = create_drawing(
        db_session,
        pid,
        source="upload",
        name="C4.20.pdf",
        storage_key=f"drawings/{pid}/c420.pdf",
        content_type="application/pdf",
    )
    link = create_manual_evidence_drawing_link(
        db_session,
        pid,
        int(spec.id),
        drawing_id=int(drawing.id),
        matched_text="C4.20",
        is_primary=True,
    )
    listed = list_evidence_drawing_links(db_session, pid, int(spec.id))
    assert [row.id for row in listed] == [link.id]
    assert get_evidence_record(db_session, pid, int(other.id)) is not None
    assert relink_evidence_to_drawings(db_session, pid, 999999) == []

    db_session.delete(link)
    db_session.commit()
    assert delete_evidence_record(db_session, pid, int(spec.id)) is True
    db_session.expire_all()
    assert get_evidence_record(db_session, pid, int(spec.id)) is None
    assert delete_evidence_record(db_session, pid, int(spec.id)) is False

    same = StorageService(db_session).get_evidence_record(pid, int(other.id))
    assert same is not None
    assert same.title == "Field report"


def test_rfi_upsert_updates_the_same_source(db_session: Session, project: Project) -> None:
    pid = cast(int, project.id)
    first = upsert_rfi_evidence_record(
        db_session,
        pid,
        source_id="rfi-9",
        title="Clarify slope",
        status="open",
        text_content="first",
    )
    second = upsert_rfi_evidence_record(
        db_session,
        pid,
        source_id="rfi-9",
        title="Clarify slope again",
        status="closed",
        text_content="second",
    )
    assert first.id == second.id
    assert second.title == "Clarify slope again"
    assert second.status == "closed"
    rows = (
        db_session.query(EvidenceRecord)
        .filter(EvidenceRecord.project_id == pid, EvidenceRecord.source_id == "rfi-9")
        .all()
    )
    assert len(rows) == 1
