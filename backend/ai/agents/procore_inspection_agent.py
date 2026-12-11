"""AI agent that scans a connected Procore account and links app inspection highlights to Procore inspections.

Runs on demand, immediately when a new highlight is saved (against cached Procore records),
and automatically twice a day (every 12 hours) via the background worker scheduler.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Iterable, Optional, cast

import httpx
from sqlalchemy.orm import Session

from config import procore_web_base_url, settings
from models.drawing_markup import DrawingMarkup
from models.models import Drawing, Project
from models.procore_inspection_link import (
    InspectionProcoreLink,
    ProcoreAccountInspection,
)
from services.procore_client import ProcoreAPIClient

logger = logging.getLogger(__name__)

INSPECTION_HIGHLIGHT_PREFIX = "Inspected:"
_NUMBER_IN_NAME_RE = re.compile(
    r"(?:#|insp(?:ection)?[\s#-]*|no\.?\s*)([A-Za-z0-9][A-Za-z0-9_-]*)",
    re.IGNORECASE,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class InspectionMatchResult:
    matched: Optional[ProcoreAccountInspection]
    status: str  # matched | unmatched | ambiguous | error
    confidence: Optional[float]
    method: str  # exact_number | normalized_number | ai_agent | none
    reason: str


AIMatcherFn = Callable[
    [str, str, Optional[str], list[ProcoreAccountInspection]],
    Awaitable[Optional[tuple[str, float, str]]],
]


def parse_app_highlight_label(label: Optional[str]) -> Optional[dict[str, str]]:
    """Parse structured inspection highlight metadata from ``DrawingMarkup.label``."""
    if not label or not label.startswith(INSPECTION_HIGHLIGHT_PREFIX):
        return None
    try:
        parsed = json.loads(label[len(INSPECTION_HIGHLIGHT_PREFIX) :])
    except (ValueError, TypeError):
        return None
    if not isinstance(parsed, dict):
        return None
    inspection_number = str(parsed.get("inspectionNumber") or "").strip()
    notes = str(parsed.get("notes") or "").strip()
    if not inspection_number:
        return None
    return {"inspectionNumber": inspection_number, "notes": notes}


def normalize_inspection_number(value: Optional[str]) -> tuple[str, Optional[str]]:
    """Return ``(alnum_upper, numeric_core_without_leading_zeros)`` for flexible matching."""
    if not value:
        return "", None
    cleaned = re.sub(r"[^A-Za-z0-9]", "", value).upper()
    digits = re.findall(r"\d+", value)
    numeric_core: Optional[str] = None
    if digits:
        joined = "".join(digits).lstrip("0") or "0"
        numeric_core = joined
    return cleaned, numeric_core


def extract_procore_inspection_number(raw: dict[str, Any]) -> Optional[str]:
    """Extract an inspection number from a Procore checklist/inspection API payload."""
    for key in ("number", "identifier", "inspection_number", "list_number"):
        val = raw.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()

    name = str(raw.get("name") or raw.get("title") or "").strip()
    if name:
        match = _NUMBER_IN_NAME_RE.search(name)
        if match:
            return match.group(1).strip()
    return None


def build_procore_inspection_url(
    procore_project_id: str,
    procore_inspection_id: str,
    raw: Optional[dict[str, Any]] = None,
) -> str:
    """Build the direct Procore web URL for an inspection."""
    if isinstance(raw, dict):
        for key in ("web_url", "url", "permalink"):
            candidate = raw.get(key)
            if isinstance(candidate, str) and candidate.startswith(("https://", "http://")):
                return candidate
    base = procore_web_base_url().rstrip("/")
    return f"{base}/{procore_project_id}/project/checklists/lists/{procore_inspection_id}"


async def _openai_match_inspection(
    app_inspection_number: str,
    notes: str,
    project_name: Optional[str],
    candidates: list[ProcoreAccountInspection],
) -> Optional[tuple[str, float, str]]:
    """Ask OpenAI to match an app inspection number + notes to a Procore inspection candidate."""
    api_key = settings.openai_api_key
    if not api_key or not candidates:
        return None

    candidate_payload = [
        {
            "procore_inspection_id": c.procore_inspection_id,
            "procore_project_id": c.procore_project_id,
            "procore_project_name": c.procore_project_name,
            "inspection_number": c.inspection_number,
            "name": c.name,
            "status": c.status,
            "inspection_type": c.inspection_type,
        }
        for c in candidates[:40]
    ]

    prompt = (
        "You are an AI agent linking a field inspection highlight in an as-built app to the "
        "corresponding inspection in the user's Procore account.\n"
        "Return strict JSON with keys: "
        '{"matched_procore_inspection_id": string | null, "confidence": number (0..1), "reason": string}.\n'
        "Only select an ID from the provided candidates if it clearly corresponds to the app inspection "
        "number or notes; otherwise return null.\n\n"
        f"App inspection number: {app_inspection_number}\n"
        f"App project name: {project_name or 'unknown'}\n"
        f"Inspector notes: {notes or 'none'}\n"
        f"Procore candidates:\n{json.dumps(candidate_payload)}"
    )

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": "gpt-4o-mini",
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
            data = resp.json()
        content = data["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        matched_id = parsed.get("matched_procore_inspection_id")
        if not matched_id:
            return None
        confidence = float(parsed.get("confidence", 0.75))
        confidence = max(0.0, min(1.0, confidence))
        reason = str(parsed.get("reason") or "Matched by AI agent.").strip()
        return str(matched_id), confidence, reason
    except Exception as exc:
        logger.warning("Procore AI inspection matcher fallback (OpenAI error): %s", exc)
        return None


def _prefer_project(
    matches: list[ProcoreAccountInspection],
    preferred_procore_project_id: Optional[str],
) -> list[ProcoreAccountInspection]:
    if not preferred_procore_project_id or len(matches) <= 1:
        return matches
    scoped = [m for m in matches if str(m.procore_project_id) == str(preferred_procore_project_id)]
    return scoped if scoped else matches


async def match_inspection_number_to_procore(
    app_inspection_number: str,
    candidates: list[ProcoreAccountInspection],
    *,
    notes: str = "",
    project_name: Optional[str] = None,
    preferred_procore_project_id: Optional[str] = None,
    ai_matcher: Optional[AIMatcherFn] = None,
) -> InspectionMatchResult:
    """Match an app inspection number against cached Procore account inspections."""
    target = app_inspection_number.strip()
    if not target:
        return InspectionMatchResult(None, "unmatched", None, "none", "Empty inspection number.")
    if not candidates:
        return InspectionMatchResult(
            None,
            "unmatched",
            None,
            "none",
            "No Procore inspections synced for this account yet.",
        )

    target_lower = target.lower()

    # Tier 1a: exact case-insensitive match on inspection_number or procore_inspection_id
    exact = [
        c
        for c in candidates
        if (c.inspection_number and c.inspection_number.strip().lower() == target_lower)
        or str(c.procore_inspection_id).strip().lower() == target_lower
    ]
    exact = _prefer_project(exact, preferred_procore_project_id)
    if len(exact) == 1:
        hit = exact[0]
        return InspectionMatchResult(
            hit,
            "matched",
            1.0,
            "exact_number",
            f"Exact match to Procore inspection #{hit.inspection_number or hit.procore_inspection_id}.",
        )

    # Tier 1b: normalized alphanumeric / numeric core match (e.g. INS-1042 <-> 1042)
    target_alnum, target_num = normalize_inspection_number(target)
    normalized: list[ProcoreAccountInspection] = []
    for c in candidates:
        c_alnum, c_num = normalize_inspection_number(c.inspection_number)
        if target_alnum and c_alnum and target_alnum == c_alnum:
            normalized.append(c)
        elif target_num and c_num and target_num == c_num:
            normalized.append(c)
    normalized = _prefer_project(normalized, preferred_procore_project_id)
    if len(normalized) == 1:
        hit = normalized[0]
        return InspectionMatchResult(
            hit,
            "matched",
            0.95,
            "normalized_number",
            f"Normalized number match to Procore inspection '{hit.name or hit.procore_inspection_id}'.",
        )

    # Tier 2: AI agent reasoning over ambiguous or non-obvious candidates
    matcher = ai_matcher or _openai_match_inspection
    pool = normalized if len(normalized) > 1 else candidates
    ai_pick = await matcher(target, notes, project_name, pool)
    if ai_pick is not None:
        matched_id, confidence, reason = ai_pick
        by_id = {str(c.procore_inspection_id): c for c in candidates}
        hit = by_id.get(str(matched_id))
        if hit is not None:
            return InspectionMatchResult(
                hit,
                "matched",
                confidence,
                "ai_agent",
                reason,
            )

    if len(normalized) > 1:
        return InspectionMatchResult(
            None,
            "ambiguous",
            0.5,
            "none",
            f"Multiple Procore inspections matched number '{target}'.",
        )

    return InspectionMatchResult(
        None,
        "unmatched",
        0.0,
        "none",
        f"No Procore inspection matched '{target}'.",
    )


async def sync_procore_account_inspections(
    db: Session,
    *,
    company_id: int,
    user_id: str,
    procore_company_id: Optional[str] = None,
    client: Optional[Any] = None,
) -> dict[str, Any]:
    """Query the user's Procore account and cache all discovered inspections."""
    now = _utcnow()
    projects_scanned = 0
    inspections_synced = 0
    errors: list[str] = []

    async def _run_with_client(api_client: Any) -> None:
        nonlocal projects_scanned, inspections_synced
        projects = await api_client.get_projects(company_id=procore_company_id)
        for proj in projects:
            proj_id = str(proj.get("id") or "").strip()
            if not proj_id:
                continue
            proj_name = str(proj.get("name") or "").strip() or None
            projects_scanned += 1
            try:
                raw_inspections = await api_client.get_checklist_lists(
                    project_id=proj_id,
                    company_id=procore_company_id,
                )
            except Exception as exc:
                msg = f"project {proj_id}: {exc}"
                logger.warning("Procore inspection sync skipped %s", msg)
                errors.append(msg)
                continue

            seen_ids: set[str] = set()
            for item in raw_inspections:
                if not isinstance(item, dict):
                    continue
                insp_id = str(item.get("id") or "").strip()
                if not insp_id:
                    continue
                seen_ids.add(insp_id)
                insp_num = extract_procore_inspection_number(item)
                name = str(item.get("name") or item.get("title") or "").strip() or None
                status = str(item.get("status") or "").strip() or None
                insp_type = None
                raw_type = item.get("inspection_type")
                if isinstance(raw_type, dict):
                    insp_type = str(raw_type.get("name") or "").strip() or None
                elif isinstance(raw_type, str):
                    insp_type = raw_type.strip() or None
                url = build_procore_inspection_url(proj_id, insp_id, item)

                existing = (
                    db.query(ProcoreAccountInspection)
                    .filter(
                        ProcoreAccountInspection.company_id == company_id,
                        ProcoreAccountInspection.procore_project_id == proj_id,
                        ProcoreAccountInspection.procore_inspection_id == insp_id,
                    )
                    .first()
                )
                if existing is None:
                    existing = ProcoreAccountInspection(
                        company_id=company_id,
                        procore_project_id=proj_id,
                        procore_project_name=proj_name,
                        procore_inspection_id=insp_id,
                        inspection_number=insp_num,
                        name=name,
                        status=status,
                        inspection_type=insp_type,
                        procore_url=url,
                        raw_json=item,
                        synced_at=now,
                    )
                    db.add(existing)
                else:
                    existing.procore_project_name = proj_name
                    existing.inspection_number = insp_num
                    existing.name = name
                    existing.status = status
                    existing.inspection_type = insp_type
                    existing.procore_url = url
                    existing.raw_json = item
                    existing.synced_at = now
                inspections_synced += 1

            # Remove inspections deleted from this Procore project
            stale_q = db.query(ProcoreAccountInspection).filter(
                ProcoreAccountInspection.company_id == company_id,
                ProcoreAccountInspection.procore_project_id == proj_id,
            )
            if seen_ids:
                stale_q = stale_q.filter(
                    ProcoreAccountInspection.procore_inspection_id.notin_(seen_ids)
                )
            stale_q.delete(synchronize_session=False)

        db.commit()

    if client is not None:
        await _run_with_client(client)
    else:
        async with ProcoreAPIClient(db, user_id) as api_client:
            await _run_with_client(api_client)

    return {
        "company_id": company_id,
        "projects_scanned": projects_scanned,
        "inspections_synced": inspections_synced,
        "errors": errors,
        "synced_at": now.isoformat(),
    }


async def reconcile_markup_link(
    db: Session,
    *,
    markup: DrawingMarkup,
    company_id: int,
    project: Optional[Project] = None,
    candidates: Optional[list[ProcoreAccountInspection]] = None,
    ai_matcher: Optional[AIMatcherFn] = None,
) -> Optional[InspectionProcoreLink]:
    """Match a single highlighted inspection markup to a cached Procore inspection and persist."""
    parsed = parse_app_highlight_label(markup.label)
    if not parsed:
        return None

    app_number = parsed["inspectionNumber"]
    notes = parsed["notes"]

    if candidates is None:
        candidates = (
            db.query(ProcoreAccountInspection)
            .filter(ProcoreAccountInspection.company_id == company_id)
            .all()
        )

    preferred_procore_project_id: Optional[str] = None
    project_name: Optional[str] = None
    project_id: Optional[int] = None
    if project is not None:
        project_id = cast(int, project.id)
        project_name = cast(Optional[str], project.name)
        raw_pid = cast(Optional[str], project.procore_project_id)
        if raw_pid and raw_pid.isdigit():
            preferred_procore_project_id = raw_pid

    match = await match_inspection_number_to_procore(
        app_number,
        candidates,
        notes=notes,
        project_name=project_name,
        preferred_procore_project_id=preferred_procore_project_id,
        ai_matcher=ai_matcher,
    )

    now = _utcnow()
    link = (
        db.query(InspectionProcoreLink)
        .filter(InspectionProcoreLink.markup_id == markup.id)
        .first()
    )
    if link is None:
        link = InspectionProcoreLink(
            project_id=project_id,
            drawing_id=markup.drawing_id,
            markup_id=markup.id,
            app_inspection_number=app_number,
        )
        db.add(link)

    link.project_id = project_id
    link.drawing_id = markup.drawing_id
    link.app_inspection_number = app_number
    link.match_status = match.status
    link.match_confidence = match.confidence
    link.match_method = match.method
    link.match_reason = match.reason
    link.last_synced_at = now
    link.updated_at = now

    if match.matched is not None:
        link.procore_account_inspection_id = match.matched.id
        link.procore_project_id = match.matched.procore_project_id
        link.procore_inspection_id = match.matched.procore_inspection_id
        link.procore_inspection_name = match.matched.name
        link.procore_url = match.matched.procore_url
    else:
        link.procore_account_inspection_id = None
        link.procore_project_id = None
        link.procore_inspection_id = None
        link.procore_inspection_name = None
        link.procore_url = None

    db.commit()
    db.refresh(link)
    return link


async def reconcile_company_inspection_links(
    db: Session,
    *,
    company_id: int,
    ai_matcher: Optional[AIMatcherFn] = None,
) -> dict[str, int]:
    """Reconcile all active highlighted inspection markups for a company against cached Procore data."""
    candidates = (
        db.query(ProcoreAccountInspection)
        .filter(ProcoreAccountInspection.company_id == company_id)
        .all()
    )
    projects = db.query(Project).filter(Project.company_id == company_id).all()
    project_by_id = {cast(int, p.id): p for p in projects}
    if not project_by_id:
        return {"total": 0, "matched": 0, "unmatched": 0}

    drawings = (
        db.query(Drawing)
        .filter(Drawing.project_id.in_(list(project_by_id.keys())))
        .all()
    )
    drawing_to_project = {
        cast(int, d.id): project_by_id[cast(int, d.project_id)]
        for d in drawings
        if cast(int, d.project_id) in project_by_id
    }
    if not drawing_to_project:
        return {"total": 0, "matched": 0, "unmatched": 0}

    markups: Iterable[DrawingMarkup] = (
        db.query(DrawingMarkup)
        .filter(
            DrawingMarkup.drawing_id.in_(list(drawing_to_project.keys())),
            DrawingMarkup.deleted_at.is_(None),
            DrawingMarkup.kind == "polyline",
        )
        .all()
    )

    total = 0
    matched = 0
    unmatched = 0
    for markup in markups:
        if not parse_app_highlight_label(markup.label):
            continue
        total += 1
        link = await reconcile_markup_link(
            db,
            markup=markup,
            company_id=company_id,
            project=drawing_to_project.get(markup.drawing_id),
            candidates=candidates,
            ai_matcher=ai_matcher,
        )
        if link and link.match_status == "matched":
            matched += 1
        else:
            unmatched += 1

    return {"total": total, "matched": matched, "unmatched": unmatched}


async def run_procore_inspection_agent_sync(
    db: Session,
    *,
    company_id: int,
    user_id: str,
    procore_company_id: Optional[str] = None,
    client: Optional[Any] = None,
    ai_matcher: Optional[AIMatcherFn] = None,
) -> dict[str, Any]:
    """Full agent run: crawl Procore account inspections, then reconcile all app highlight links."""
    crawl = await sync_procore_account_inspections(
        db,
        company_id=company_id,
        user_id=user_id,
        procore_company_id=procore_company_id,
        client=client,
    )
    links = await reconcile_company_inspection_links(
        db,
        company_id=company_id,
        ai_matcher=ai_matcher,
    )
    return {
        **crawl,
        "links_total": links["total"],
        "links_matched": links["matched"],
        "links_unmatched": links["unmatched"],
    }
