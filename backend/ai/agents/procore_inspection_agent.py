"""AI agent that scans a connected Procore account, updates the Cross-System RAG index,
links app inspection highlights to dynamic Procore deep links, and invokes the Discrepancy Agent.

Runs:
- Immediately when a Procore account is connected (OAuth callback / company switch)
- Lazily/immediately when highlights are saved (against cached Procore + RAG context)
- Automatically twice a day (every 12 hours) via the background worker scheduler.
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

from ai.agents.discrepancy_agent import (
    NotesConflictCheckerFn,
    run_discrepancy_agent_for_company,
)
from ai.rag.procore_asbuilt_rag import (
    EmbedFn,
    index_asbuilt_highlight,
    index_procore_attachment,
    index_procore_inspection,
    retrieve_rag_context,
)
from config import procore_web_base_url, settings
from errors import ProcoreAuthExpired, ProcoreNotConnected, ProcoreRateLimited
from models.drawing_markup import DrawingMarkup
from models.models import Drawing, Project
from models.procore_inspection_link import (
    InspectionProcoreLink,
    ProcoreAccountInspection,
)
from services.procore_client import ProcoreAPIClient

logger = logging.getLogger(__name__)

INSPECTION_HIGHLIGHT_PREFIX = "Inspected:"
INSPECTED_LEGACY_LABEL = "Inspected"
UNNUMBERED_APP_INSPECTION_PREFIX = "markup-"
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
    method: str  # exact_number | normalized_number | rag_disambiguated | rag_lexical_fallback | ai_agent | none
    reason: str


AIMatcherFn = Callable[
    [str, str, Optional[str], list[ProcoreAccountInspection]],
    Awaitable[Optional[tuple[str, float, str]]],
]


def parse_inspection_highlight(label: Optional[str]) -> Optional[dict[str, str]]:
    """Parse any inspection highlight label; ``inspectionNumber`` may be empty.

    Mirrors the client's ``isInspectionHighlightMarkup``: legacy ``"Inspected"`` labels and
    ``"Inspected:{...}"`` labels both count. Returns ``None`` for non-inspection labels.
    """
    if label == INSPECTED_LEGACY_LABEL:
        return {"inspectionNumber": "", "notes": ""}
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
    return {"inspectionNumber": inspection_number, "notes": notes}


def parse_app_highlight_label(label: Optional[str]) -> Optional[dict[str, str]]:
    """Parse inspection highlight metadata; ``None`` unless an inspection number is present."""
    parsed = parse_inspection_highlight(label)
    if not parsed or not parsed["inspectionNumber"]:
        return None
    return parsed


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


def infer_procore_inspection_tool_segment(raw: Optional[dict[str, Any]]) -> str:
    """Dynamically determine the Procore inspection tool path segment (e.g. ``quality`` vs ``safety``)."""
    if not isinstance(raw, dict):
        return "quality"
    for key in ("tool_slug", "inspection_tool", "category", "tool"):
        val = raw.get(key)
        if isinstance(val, str) and val.strip():
            lowered = val.strip().lower()
            if "safety" in lowered:
                return "safety"
            if "quality" in lowered:
                return "quality"
            if re.fullmatch(r"[a-z0-9_-]{2,40}", lowered):
                return lowered
    insp_type = raw.get("inspection_type")
    type_name = (
        str(insp_type.get("name") or "") if isinstance(insp_type, dict) else str(insp_type or "")
    ).lower()
    name = str(raw.get("name") or "").lower()
    if "safety" in type_name or "osha" in type_name or "safety inspection" in name:
        return "safety"
    return "quality"


def build_procore_inspection_url(
    procore_project_id: str,
    procore_inspection_id: str,
    raw: Optional[dict[str, Any]] = None,
    *,
    procore_company_id: Optional[str] = None,
) -> str:
    """Build the direct Procore web URL dynamically for any inspection type/tool."""
    if isinstance(raw, dict):
        for key in ("web_url", "html_url", "url", "permalink"):
            candidate = raw.get(key)
            if isinstance(candidate, str) and candidate.startswith(("https://", "http://")):
                return candidate
        links = raw.get("links")
        if isinstance(links, dict):
            for key in ("web", "html", "self"):
                candidate = links.get(key)
                if isinstance(candidate, str) and candidate.startswith(("https://", "http://")):
                    return candidate

    base = procore_web_base_url().rstrip("/")
    company_id = (procore_company_id or "").strip()
    if not company_id and isinstance(raw, dict) and raw.get("company_id") is not None:
        company_id = str(raw["company_id"]).strip()

    if company_id and company_id.isdigit():
        tool_segment = infer_procore_inspection_tool_segment(raw)
        return (
            f"{base}/webclients/host/companies/{company_id}"
            f"/projects/{procore_project_id}/tools/inspections/{tool_segment}/{procore_inspection_id}"
        )

    return f"{base}/{procore_project_id}/project/checklists/lists/{procore_inspection_id}"


async def _openai_match_inspection(
    app_inspection_number: str,
    notes: str,
    project_name: Optional[str],
    candidates: list[ProcoreAccountInspection],
) -> Optional[tuple[str, float, str]]:
    """Ask OpenAI to match an app inspection number + notes to a Procore inspection candidate."""
    from observability.degraded import mark_degraded, with_ai_fallback

    api_key = settings.openai_api_key
    model = settings.openai_chat_model
    if not candidates:
        return None
    if not api_key:
        mark_degraded(
            "AI_DEGRADED",
            "AI inspection matcher unavailable; using deterministic match.",
            feature="procore_inspection_matcher",
            model=model,
            error_type="MissingAPIKey",
        )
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
            "raw_excerpt": {
                k: (c.raw_json or {}).get(k)
                for k in ("trade", "location", "description", "spec_section", "attachments")
                if isinstance(c.raw_json, dict) and (c.raw_json or {}).get(k)
            },
        }
        for c in candidates[:30]
    ]

    prompt = (
        "You are an AI agent linking a field inspection highlight in Procore-Asbuilt to the "
        "corresponding inspection in the user's Procore account.\n"
        "Note that Procore inspection numbers (e.g. #1) may repeat across different inspection types, "
        "trades, or buildings — use trade, location, description, attachment filenames, and notes to "
        "select the exact match.\n"
        "Return strict JSON with keys: "
        '{"matched_procore_inspection_id": string | null, "confidence": number (0..1), "reason": string}.\n'
        "Only select an ID from the provided candidates if it clearly corresponds to the app inspection "
        "number or notes; otherwise return null.\n\n"
        f"App inspection number: {app_inspection_number}\n"
        f"App project name: {project_name or 'unknown'}\n"
        f"Inspector notes: {notes or 'none'}\n"
        f"Procore candidates:\n{json.dumps(candidate_payload)}"
    )

    async def _call() -> Optional[tuple[str, float, str]]:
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

    return await with_ai_fallback(
        "procore_inspection_matcher",
        _call,
        lambda: None,
        model=model,
        message="AI inspection matcher unavailable; using deterministic match.",
    )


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
    db: Optional[Session] = None,
    company_id: Optional[int] = None,
    ai_matcher: Optional[AIMatcherFn] = None,
    embed_fn: Optional[EmbedFn] = None,
) -> InspectionMatchResult:
    """Match an app inspection number + notes against cached Procore inspections using RAG + AI."""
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

    # Tier 2a: Cross-System RAG retrieval to disambiguate duplicate numbers (e.g. two #1 inspections)
    # or rank top candidates by trade/location/attachment context before invoking the LLM.
    by_procore_id = {str(c.procore_inspection_id): c for c in candidates}
    rag_ranked: list[ProcoreAccountInspection] = []
    if db is not None and company_id is not None:
        rag_hits = await retrieve_rag_context(
            db,
            company_id=company_id,
            query=f"{project_name or ''} {notes}".strip(),
            inspection_number=target,
            source_systems=("procore",),
            top_k=10,
            embed_fn=embed_fn,
        )
        # Aggregate best RAG score per Procore inspection (includes attachment chunks!)
        scores_by_id: dict[str, float] = {}
        for h in rag_hits:
            meta = h.doc.metadata_json or {}
            pid = str(meta.get("procore_inspection_id") or "")
            if pid and pid in by_procore_id:
                scores_by_id[pid] = max(scores_by_id.get(pid, 0.0), h.score)

        # If multiple inspections share the same number (like #1), check if RAG clearly separates them
        shared_pool = exact if len(exact) > 1 else normalized
        if len(shared_pool) > 1 and notes.strip():
            scored_shared = sorted(
                ((scores_by_id.get(str(c.procore_inspection_id), 0.0), c) for c in shared_pool),
                key=lambda pair: pair[0],
                reverse=True,
            )
            best_score, best_cand = scored_shared[0]
            second_score = scored_shared[1][0]
            if best_score >= 0.35 and (best_score - second_score) >= 0.08:
                from observability.degraded import has_degraded_feature

                # Lexical-only ranking after embedding fallback must not look model-backed.
                method = (
                    "rag_lexical_fallback"
                    if has_degraded_feature("rag_embeddings")
                    else "rag_disambiguated"
                )
                return InspectionMatchResult(
                    best_cand,
                    "matched",
                    min(0.95, max(0.75, round(best_score, 2))),
                    method,
                    f"Disambiguated #{target} via Cross-System RAG context to '{best_cand.name or best_cand.procore_inspection_id}'.",
                )

        rag_ranked = [
            by_procore_id[pid]
            for pid, _ in sorted(scores_by_id.items(), key=lambda kv: kv[1], reverse=True)
        ]

    # Tier 2b: AI agent reasoning over RAG-ranked candidates
    matcher = ai_matcher or _openai_match_inspection
    pool = (
        exact
        if len(exact) > 1
        else normalized
        if len(normalized) > 1
        else rag_ranked
        if rag_ranked
        else candidates
    )
    ai_pick = await matcher(target, notes, project_name, pool)
    if ai_pick is not None:
        matched_id, confidence, reason = ai_pick
        hit = by_procore_id.get(str(matched_id))
        if hit is not None:
            return InspectionMatchResult(
                hit,
                "matched",
                confidence,
                "ai_agent",
                reason,
            )

    if len(exact) > 1 or len(normalized) > 1:
        return InspectionMatchResult(
            None,
            "ambiguous",
            0.5,
            "none",
            f"Multiple Procore inspections matched number '{target}'. Add trade or location in notes to disambiguate.",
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
    embed_fn: Optional[EmbedFn] = None,
) -> dict[str, Any]:
    """Query the user's Procore account, cache all inspections, and index them + attachments into RAG."""
    now = _utcnow()
    projects_scanned = 0
    inspections_synced = 0
    rag_indexed = 0
    errors: list[str] = []

    local_projects = db.query(Project).filter(Project.company_id == company_id).all()
    local_proj_by_procore_id = {
        str(p.procore_project_id): cast(int, p.id)
        for p in local_projects
        if getattr(p, "procore_project_id", None)
    }

    async def _run_with_client(api_client: Any) -> None:
        nonlocal projects_scanned, inspections_synced, rag_indexed
        projects = await api_client.get_projects(company_id=procore_company_id)
        for proj in projects:
            proj_id = str(proj.get("id") or "").strip()
            if not proj_id:
                continue
            proj_name = str(proj.get("name") or "").strip() or None
            local_project_id = local_proj_by_procore_id.get(proj_id)
            projects_scanned += 1
            try:
                raw_inspections = await api_client.get_checklist_lists(
                    project_id=proj_id,
                    company_id=procore_company_id,
                )
            except (ProcoreAuthExpired, ProcoreNotConnected, ProcoreRateLimited):
                raise
            except Exception as exc:
                from observability.side_effects import log_side_effect_failed

                msg = f"project {proj_id}: {exc}"
                log_side_effect_failed(logger, "PROCORE_INSPECTION_SYNC_SKIPPED", project_id=proj_id)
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
                url = build_procore_inspection_url(
                    proj_id,
                    insp_id,
                    item,
                    procore_company_id=procore_company_id,
                )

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
                db.flush()
                inspections_synced += 1

                # Index inspection into the unified Cross-System RAG store
                await index_procore_inspection(
                    db,
                    existing,
                    project_id=local_project_id,
                    embed_fn=embed_fn,
                )
                rag_indexed += 1

                # Index any inline attachments/extracted text attached to this Procore inspection
                attachments = item.get("attachments")
                if isinstance(attachments, list):
                    for idx, att in enumerate(attachments[:10]):
                        if not isinstance(att, dict):
                            continue
                        att_id = str(att.get("id") or idx)
                        filename = str(att.get("filename") or att.get("name") or f"attachment-{att_id}")
                        att_text = str(att.get("extracted_text") or att.get("text") or filename)
                        await index_procore_attachment(
                            db,
                            inspection=existing,
                            attachment_id=att_id,
                            filename=filename,
                            extracted_text=att_text,
                            project_id=local_project_id,
                            embed_fn=embed_fn,
                        )
                        rag_indexed += 1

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
        "rag_documents_indexed": rag_indexed,
        "errors": errors,
        "synced_at": now.isoformat(),
    }


async def reconcile_markup_link(
    db: Session,
    *,
    markup: DrawingMarkup,
    company_id: int,
    project: Optional[Project] = None,
    drawing: Optional[Drawing] = None,
    candidates: Optional[list[ProcoreAccountInspection]] = None,
    ai_matcher: Optional[AIMatcherFn] = None,
    embed_fn: Optional[EmbedFn] = None,
) -> Optional[InspectionProcoreLink]:
    """Index highlight into Asbuilt RAG, match to Procore inspection, and persist link."""
    parsed = parse_inspection_highlight(markup.label)
    if not parsed:
        return None

    notes = parsed["notes"]
    has_number = bool(parsed["inspectionNumber"])
    app_number = parsed["inspectionNumber"] or f"{UNNUMBERED_APP_INSPECTION_PREFIX}{markup.id}"

    if drawing is None:
        drawing = db.get(Drawing, markup.drawing_id)

    # Index Asbuilt highlight into the shared Cross-System RAG store
    await index_asbuilt_highlight(
        db,
        company_id=company_id,
        markup=markup,
        inspection_number=app_number,
        notes=notes,
        project=project,
        drawing=drawing,
        embed_fn=embed_fn,
    )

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

    if has_number:
        match = await match_inspection_number_to_procore(
            app_number,
            candidates,
            notes=notes,
            project_name=project_name,
            preferred_procore_project_id=preferred_procore_project_id,
            db=db,
            company_id=company_id,
            ai_matcher=ai_matcher,
            embed_fn=embed_fn,
        )
    else:
        match = InspectionMatchResult(
            matched=None,
            status="unmatched",
            confidence=None,
            method="none",
            reason="Highlight has no inspection number; no Procore inspection matched its drawing anchors.",
        )

    if match.matched is None and candidates:
        # 3-agent spatial/contextual anchor bridge (FieldDrawingAgent -> ProcoreProjectAgent ->
        # InspectionAnchorBridgeAgent); the only matcher for highlights without a number.
        from ai.agents.field_drawing_agent import build_highlight_anchor_profile
        from ai.agents.inspection_anchor_bridge_agent import InspectionAnchorBridgeAgent
        from ai.agents.procore_project_agent import build_procore_inspection_profile

        highlight_profile = build_highlight_anchor_profile(db, markup, project_id=project_id)
        procore_profiles = [build_procore_inspection_profile(c) for c in candidates]
        decision = await InspectionAnchorBridgeAgent().match_highlight(
            highlight_profile,
            procore_profiles,
            preferred_procore_project_id=preferred_procore_project_id,
        )
        if decision.status == "matched" and decision.matched_procore_inspection_id:
            matched_row = next(
                (
                    c
                    for c in candidates
                    if str(c.procore_inspection_id) == str(decision.matched_procore_inspection_id)
                ),
                None,
            )
            if matched_row is not None:
                match = InspectionMatchResult(
                    matched=matched_row,
                    status="matched",
                    confidence=decision.confidence,
                    method=decision.method,
                    reason=decision.reason,
                )
        elif not has_number:
            match = InspectionMatchResult(
                matched=None,
                status=decision.status,
                confidence=decision.confidence,
                method=decision.method,
                reason=decision.reason,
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
    embed_fn: Optional[EmbedFn] = None,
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
    drawing_by_id = {cast(int, d.id): d for d in drawings}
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
        if not parse_inspection_highlight(markup.label):
            continue
        total += 1
        link = await reconcile_markup_link(
            db,
            markup=markup,
            company_id=company_id,
            project=drawing_to_project.get(markup.drawing_id),
            drawing=drawing_by_id.get(markup.drawing_id),
            candidates=candidates,
            ai_matcher=ai_matcher,
            embed_fn=embed_fn,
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
    embed_fn: Optional[EmbedFn] = None,
    notes_conflict_checker: Optional[NotesConflictCheckerFn] = None,
) -> dict[str, Any]:
    """Full run: crawl Procore & index RAG -> reconcile Asbuilt links -> run Discrepancy Agent."""
    crawl = await sync_procore_account_inspections(
        db,
        company_id=company_id,
        user_id=user_id,
        procore_company_id=procore_company_id,
        client=client,
        embed_fn=embed_fn,
    )
    links = await reconcile_company_inspection_links(
        db,
        company_id=company_id,
        ai_matcher=ai_matcher,
        embed_fn=embed_fn,
    )
    discrepancies = await run_discrepancy_agent_for_company(
        db,
        company_id=company_id,
        notes_conflict_checker=notes_conflict_checker,
    )
    return {
        **crawl,
        "links_total": links["total"],
        "links_matched": links["matched"],
        "links_unmatched": links["unmatched"],
        "discrepancies_open": discrepancies["open"],
        "discrepancies_resolved": discrepancies["resolved"],
    }
