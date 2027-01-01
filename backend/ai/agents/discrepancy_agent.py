"""Agent 3: Cross-System Discrepancy Agent (Procore <-> Procore-Asbuilt).

Compares Procore inspections & attachments against Procore-Asbuilt master-drawing
highlights using the shared Cross-System RAG store to flag:
- ``status_mismatch``: Pass/Fail conflicts between Asbuilt and Procore
- ``missing_asbuilt``: Procore inspection requires an As-Built document, but none is highlighted yet
- ``unmatched_in_procore``: Highlighted inspection number could not be matched in Procore
- ``notes_conflict``: AI-detected factual contradiction between Asbuilt notes and Procore/attachment notes
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional, cast

import httpx
from sqlalchemy.orm import Session

from ai.rag.procore_asbuilt_rag import (
    EmbedFn,
    extract_procore_as_built_required,
    retrieve_rag_context,
)
from config import settings
from models.drawing_markup import DrawingMarkup
from models.inspection_discrepancy import InspectionDiscrepancy
from models.models import Drawing, Project
from models.procore_inspection_link import (
    InspectionProcoreLink,
    ProcoreAccountInspection,
)

logger = logging.getLogger(__name__)

NotesConflictCheckerFn = Callable[
    [str, str, list[str]],
    Awaitable[Optional[tuple[str, str]]],  # (title, details) if conflict exists
]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def classify_procore_inspection_outcome(inspection: ProcoreAccountInspection) -> Optional[str]:
    """Return ``'Passed'``, ``'Failed'``, or ``None`` (indeterminate) from Procore fields."""
    raw = inspection.raw_json if isinstance(inspection.raw_json, dict) else {}

    # Check deficient item counters if present
    for key in ("deficient_item_count", "deficient_count", "failed_item_count"):
        val = raw.get(key)
        if isinstance(val, (int, float)) and val > 0:
            return "Failed"
    summary = raw.get("item_status_counts") or raw.get("summary")
    if isinstance(summary, dict):
        for key in ("deficient", "failed", "no"):
            val = summary.get(key)
            if isinstance(val, (int, float)) and val > 0:
                return "Failed"

    status = (inspection.status or "").strip().lower()
    if status in ("failed", "deficient", "rejected"):
        return "Failed"
    if status in ("passed", "conforming", "approved", "closed", "completed"):
        return "Passed"
    return None


async def _openai_check_notes_conflict(
    app_notes: str,
    app_status: str,
    procore_rag_snippets: list[str],
) -> Optional[tuple[str, str]]:
    """Ask OpenAI whether Asbuilt inspector notes contradict Procore inspection/attachment context."""
    from observability.degraded import mark_degraded, with_ai_fallback

    api_key = settings.openai_api_key
    model = settings.openai_chat_model
    if not app_notes.strip() or not procore_rag_snippets:
        return None
    if not api_key:
        mark_degraded(
            "AI_DEGRADED",
            "AI notes unavailable; showing rule-based results.",
            feature="discrepancy_notes",
            model=model,
            error_type="MissingAPIKey",
        )
        return None

    prompt = (
        "Compare the field inspector's notes from Procore-Asbuilt against the Procore inspection "
        "and attachment excerpts below. Report a conflict ONLY if there is a clear factual "
        "contradiction (e.g., location, pass/fail finding, or required rework).\n"
        'Return strict JSON: {"has_conflict": boolean, "title": string, "details": string}.\n\n'
        f"Procore-Asbuilt status: {app_status}\n"
        f"Procore-Asbuilt notes: {app_notes}\n\n"
        "Procore RAG context:\n" + "\n---\n".join(procore_rag_snippets[:4])
    )

    async def _call() -> Optional[tuple[str, str]]:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "temperature": 0,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {
                            "role": "system",
                            "content": "Respond only with valid JSON matching the requested schema.",
                        },
                        {"role": "user", "content": prompt},
                    ],
                },
            )
            resp.raise_for_status()
            parsed = json.loads(resp.json()["choices"][0]["message"]["content"])
        if parsed.get("has_conflict"):
            title = str(parsed.get("title") or "Notes conflict between Asbuilt and Procore")[:255]
            details = str(parsed.get("details") or "").strip()
            if details:
                return title, details
        return None

    return await with_ai_fallback(
        "discrepancy_notes",
        _call,
        lambda: None,
        model=model,
        message="AI notes unavailable; showing rule-based results.",
    )


def _upsert_discrepancy(
    db: Session,
    *,
    company_id: int,
    project_id: Optional[int],
    drawing_id: Optional[int],
    markup_id: Optional[int],
    procore_account_inspection_id: Optional[int],
    app_inspection_number: Optional[str],
    discrepancy_type: str,
    severity: str,
    title: str,
    details: str,
    asbuilt_status: Optional[str],
    procore_status: Optional[str],
    procore_url: Optional[str],
) -> InspectionDiscrepancy:
    now = _utcnow()
    q = db.query(InspectionDiscrepancy).filter(
        InspectionDiscrepancy.company_id == company_id,
        InspectionDiscrepancy.discrepancy_type == discrepancy_type,
        InspectionDiscrepancy.status.in_(("open", "dismissed")),
    )
    if markup_id is not None:
        q = q.filter(InspectionDiscrepancy.markup_id == markup_id)
    else:
        q = q.filter(
            InspectionDiscrepancy.markup_id.is_(None),
            InspectionDiscrepancy.procore_account_inspection_id == procore_account_inspection_id,
        )

    row = q.first()
    if row is not None and row.status == "dismissed":
        # User manually dismissed this discrepancy — keep it dismissed across syncs
        row.updated_at = now
        db.flush()
        return row
    if row is None:
        row = InspectionDiscrepancy(
            company_id=company_id,
            project_id=project_id,
            drawing_id=drawing_id,
            markup_id=markup_id,
            procore_account_inspection_id=procore_account_inspection_id,
            app_inspection_number=app_inspection_number,
            discrepancy_type=discrepancy_type,
            severity=severity,
            title=title[:255],
            details=details,
            asbuilt_status=asbuilt_status,
            procore_status=procore_status,
            procore_url=procore_url,
            status="open",
            detected_at=now,
            updated_at=now,
        )
        db.add(row)
    else:
        row.project_id = project_id
        row.drawing_id = drawing_id
        row.procore_account_inspection_id = procore_account_inspection_id
        row.app_inspection_number = app_inspection_number
        row.severity = severity
        row.title = title[:255]
        row.details = details
        row.asbuilt_status = asbuilt_status
        row.procore_status = procore_status
        row.procore_url = procore_url
        row.updated_at = now
    db.flush()
    return row


async def run_discrepancy_agent_for_company(
    db: Session,
    *,
    company_id: int,
    notes_conflict_checker: Optional[NotesConflictCheckerFn] = None,
    embed_fn: Optional[EmbedFn] = None,
) -> dict[str, int]:
    """Audit all Procore inspections & Asbuilt highlights for a company and record discrepancies."""
    from ai.agents.procore_inspection_agent import (
        UNNUMBERED_APP_INSPECTION_PREFIX,
        parse_inspection_highlight,
    )

    now = _utcnow()
    procore_inspections = (
        db.query(ProcoreAccountInspection)
        .filter(ProcoreAccountInspection.company_id == company_id)
        .all()
    )
    insp_by_id = {insp.id: insp for insp in procore_inspections}

    projects = db.query(Project).filter(Project.company_id == company_id).all()
    project_ids = [cast(int, p.id) for p in projects]
    project_by_procore_id = {
        str(p.procore_project_id): cast(int, p.id)
        for p in projects
        if getattr(p, "procore_project_id", None)
    }

    links: list[InspectionProcoreLink] = []
    if project_ids:
        links = (
            db.query(InspectionProcoreLink)
            .filter(InspectionProcoreLink.project_id.in_(project_ids))
            .all()
        )

    active_ids: set[int] = set()
    matched_procore_ids: set[int] = set()
    checker = notes_conflict_checker or _openai_check_notes_conflict

    for link in links:
        markup = db.get(DrawingMarkup, link.markup_id) if link.markup_id else None
        if markup is None or markup.deleted_at is not None:
            continue

        parsed = parse_inspection_highlight(markup.label) or {
            "inspectionNumber": link.app_inspection_number,
            "notes": "",
        }
        unnumbered = str(link.app_inspection_number or "").startswith(
            UNNUMBERED_APP_INSPECTION_PREFIX
        )
        subject = (
            "Highlighted area (no inspection number)"
            if unnumbered
            else f"Inspection #{link.app_inspection_number}"
        )
        app_status = (markup.status or "").strip()

        # 1. Unmatched in Procore (only flag once Procore inspections have been synced)
        if link.match_status != "matched" or link.procore_account_inspection_id is None:
            if procore_inspections:
                row = _upsert_discrepancy(
                    db,
                    company_id=company_id,
                    project_id=link.project_id,
                    drawing_id=link.drawing_id,
                    markup_id=link.markup_id,
                    procore_account_inspection_id=None,
                    app_inspection_number=link.app_inspection_number,
                    discrepancy_type="unmatched_in_procore",
                    severity="medium",
                    title=f"{subject} not matched in Procore",
                    details=(
                        link.match_reason
                        or f"{subject} could not be linked to a Procore inspection."
                    ),
                    asbuilt_status=app_status or None,
                    procore_status=None,
                    procore_url=None,
                )
                active_ids.add(row.id)
            continue

        matched_procore_ids.add(link.procore_account_inspection_id)
        procore_insp = insp_by_id.get(link.procore_account_inspection_id)
        if procore_insp is None:
            continue

        # 2. Pass/Fail status mismatch
        procore_outcome = classify_procore_inspection_outcome(procore_insp)
        if app_status in ("Passed", "Failed") and procore_outcome and app_status != procore_outcome:
            row = _upsert_discrepancy(
                db,
                company_id=company_id,
                project_id=link.project_id,
                drawing_id=link.drawing_id,
                markup_id=link.markup_id,
                procore_account_inspection_id=procore_insp.id,
                app_inspection_number=link.app_inspection_number,
                discrepancy_type="status_mismatch",
                severity="high",
                title=f"Status mismatch for {subject}",
                details=(
                    f"Procore-Asbuilt recorded '{app_status}', but Procore inspection "
                    f"'{procore_insp.name or procore_insp.procore_inspection_id}' shows "
                    f"'{procore_insp.status or procore_outcome}'."
                ),
                asbuilt_status=app_status,
                procore_status=procore_insp.status or procore_outcome,
                procore_url=procore_insp.procore_url,
            )
            active_ids.add(row.id)

        # 3. Notes conflict via Cross-System RAG context
        if parsed["notes"]:
            rag_hits = await retrieve_rag_context(
                db,
                company_id=company_id,
                query=f"{link.app_inspection_number} {parsed['notes']}",
                inspection_number=link.app_inspection_number,
                source_systems=("procore",),
                top_k=4,
                embed_fn=embed_fn,
            )
            snippets = [h.doc.content for h in rag_hits]
            conflict = await checker(parsed["notes"], app_status or "unknown", snippets)
            if conflict is not None:
                c_title, c_details = conflict
                row = _upsert_discrepancy(
                    db,
                    company_id=company_id,
                    project_id=link.project_id,
                    drawing_id=link.drawing_id,
                    markup_id=link.markup_id,
                    procore_account_inspection_id=procore_insp.id,
                    app_inspection_number=link.app_inspection_number,
                    discrepancy_type="notes_conflict",
                    severity="medium",
                    title=c_title,
                    details=c_details,
                    asbuilt_status=app_status or None,
                    procore_status=procore_insp.status,
                    procore_url=procore_insp.procore_url,
                )
                active_ids.add(row.id)

    # 4. Missing As-Built highlight for Procore inspections marked "Document As-Built Required? = Yes"
    for insp in procore_inspections:
        if insp.id in matched_procore_ids:
            continue
        if not extract_procore_as_built_required(insp.raw_json):
            continue
        local_project_id = project_by_procore_id.get(str(insp.procore_project_id))
        row = _upsert_discrepancy(
            db,
            company_id=company_id,
            project_id=local_project_id,
            drawing_id=None,
            markup_id=None,
            procore_account_inspection_id=insp.id,
            app_inspection_number=insp.inspection_number,
            discrepancy_type="missing_asbuilt",
            severity="high",
            title=f"As-Built highlight missing for Procore '{insp.name or insp.procore_inspection_id}'",
            details=(
                f"Procore inspection #{insp.inspection_number or insp.procore_inspection_id} "
                f"('{insp.name or 'Untitled'}') has Document As-Built Required = Yes, "
                "but no highlighted area is linked in Procore-Asbuilt yet."
            ),
            asbuilt_status=None,
            procore_status=insp.status,
            procore_url=insp.procore_url,
        )
        active_ids.add(row.id)

    # Auto-resolve previously open discrepancies that are now fixed
    open_rows = (
        db.query(InspectionDiscrepancy)
        .filter(
            InspectionDiscrepancy.company_id == company_id,
            InspectionDiscrepancy.status == "open",
        )
        .all()
    )
    resolved_count = 0
    still_open_count = 0
    for row in open_rows:
        if row.id not in active_ids:
            row.status = "resolved"
            row.updated_at = now
            resolved_count += 1
        else:
            still_open_count += 1

    db.commit()
    return {
        "open": still_open_count,
        "resolved": resolved_count,
    }
