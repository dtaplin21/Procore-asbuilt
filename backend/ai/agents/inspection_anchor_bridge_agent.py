"""Agent 3: Middle Anchor-Matching Bridge Agent (Field Align <-> Procore).

Inspects the structured profiles emitted by:
- Agent 1 (FieldDrawingAgent): HighlightAnchorProfile
- Agent 2 (ProcoreProjectAgent): ProcoreInspectionProfile

Finds matching anchors (inspection number, station, region/location, landmark,
text label, trade/type, notes) to link each Field Align highlighted area to its
specific Procore inspection number and direct Procore page URL, persisting the
result to ``InspectionProcoreLink``.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional, Sequence

import httpx
from sqlalchemy.orm import Session

from ai.agents.anchor_schemas import (
    Anchor,
    AnchorMatchDecision,
    HighlightAnchorProfile,
    ProcoreInspectionProfile,
)
from config import settings
from models.procore_inspection_link import InspectionProcoreLink
from observability.degraded import with_ai_fallback

logger = logging.getLogger(__name__)

_ANCHOR_MATCH_THRESHOLD = 0.45
_ANCHOR_CLEAR_MARGIN = 0.15

AnchorTiebreakerFn = Callable[
    [HighlightAnchorProfile, list[ProcoreInspectionProfile]],
    Awaitable[Optional[tuple[str, float, str]]],  # (procore_inspection_id, confidence, reason)
]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_number(value: Optional[str]) -> tuple[str, Optional[str]]:
    if not value:
        return "", None
    cleaned = re.sub(r"[^A-Za-z0-9]", "", value).upper()
    digits = re.findall(r"\d+", value)
    numeric_core = ("".join(digits).lstrip("0") or "0") if digits else None
    return cleaned, numeric_core


def _prefer_procore_project(
    candidates: list[ProcoreInspectionProfile],
    preferred_procore_project_id: Optional[str],
) -> list[ProcoreInspectionProfile]:
    if not preferred_procore_project_id:
        return candidates
    scoped = [
        c for c in candidates if str(c.procore_project_id) == str(preferred_procore_project_id)
    ]
    return scoped or candidates


def _anchor_matches(a: Anchor, b: Anchor) -> bool:
    """Return True if two anchors from Field Align and Procore represent the same clue."""
    if a.normalized == b.normalized:
        return True
    # Allow substring match for meaningful multi-character location/label tokens
    if a.kind in ("region", "landmark", "text_label", "trade_type") and b.kind in (
        "region",
        "landmark",
        "text_label",
        "trade_type",
    ):
        if len(a.normalized) >= 4 and len(b.normalized) >= 4:
            if a.normalized in b.normalized or b.normalized in a.normalized:
                return True
    return False


def score_anchor_overlap(
    highlight: HighlightAnchorProfile,
    procore: ProcoreInspectionProfile,
) -> tuple[float, list[str]]:
    """Compute weighted anchor overlap score and human-readable matched anchor descriptions."""
    score = 0.0
    matched: list[str] = []
    seen_labels: set[str] = set()

    # Direct anchor-to-anchor comparison
    for fa in highlight.anchors:
        if fa.kind == "inspection_number":
            continue
        for pa in procore.anchors:
            if pa.kind == "inspection_number":
                continue
            if _anchor_matches(fa, pa):
                label = f"{fa.kind}:{fa.value}"
                if label not in seen_labels:
                    seen_labels.add(label)
                    matched.append(label)
                    score += max(fa.weight, pa.weight)
                break

    # Cross-check highlight spatial tokens against Procore name / notes text
    procore_blob = " ".join(
        part
        for part in (
            procore.name or "",
            procore.inspection_type or "",
            " ".join(a.value for a in procore.anchors),
        )
        if part
    ).lower()
    if procore_blob:
        for fa in highlight.anchors:
            if fa.kind not in ("station", "region", "landmark"):
                continue
            label = f"{fa.kind}:{fa.value}"
            if label in seen_labels:
                continue
            if len(fa.normalized) >= 3 and fa.normalized in procore_blob:
                seen_labels.add(label)
                matched.append(label)
                score += fa.weight * 0.85

    return round(min(score, 0.99), 3), matched


async def _openai_anchor_tiebreaker(
    highlight: HighlightAnchorProfile,
    candidates: list[ProcoreInspectionProfile],
) -> Optional[tuple[str, float, str]]:
    """Optional LLM tie-breaker using only the two agents' anchor profiles."""
    api_key = getattr(settings, "openai_api_key", None)
    if not api_key or not candidates:
        return None

    model = getattr(settings, "openai_chat_model", "gpt-6.3-astra")
    payload = {
        "highlight": {
            "markup_id": highlight.markup_id,
            "inspection_number": highlight.inspection_number,
            "inspection_type": highlight.inspection_type,
            "notes": highlight.notes,
            "anchors": [{"kind": a.kind, "value": a.value} for a in highlight.anchors[:16]],
        },
        "procore_candidates": [
            {
                "procore_inspection_id": c.procore_inspection_id,
                "inspection_number": c.inspection_number,
                "name": c.name,
                "inspection_type": c.inspection_type,
                "anchors": [{"kind": a.kind, "value": a.value} for a in c.anchors[:12]],
            }
            for c in candidates[:12]
        ],
    }

    async def _call() -> Optional[tuple[str, float, str]]:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": model,
                    "temperature": 0,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                "You are the middle anchor-matching agent between Field Align "
                                "and Procore. Given a highlight's anchors and Procore inspection "
                                "candidates, return JSON: "
                                '{"procore_inspection_id": string|null, "confidence": 0..1, "reason": string}.'
                            ),
                        },
                        {"role": "user", "content": json.dumps(payload)},
                    ],
                },
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            chosen_id = parsed.get("procore_inspection_id")
            if not chosen_id:
                return None
            conf = float(parsed.get("confidence") or 0.7)
            reason = str(parsed.get("reason") or "Matched by anchor bridge LLM tie-breaker")
            return str(chosen_id), min(max(conf, 0.0), 1.0), reason

    return await with_ai_fallback(
        "procore_anchor_bridge",
        _call,
        lambda: None,
        model=model,
        message="Anchor bridge AI tie-breaker unavailable; using deterministic anchor matching.",
    )


class InspectionAnchorBridgeAgent:
    """Agent 3: matches Field Align highlight anchors to Procore project inspections."""

    async def match_highlight(
        self,
        highlight: HighlightAnchorProfile,
        procore_profiles: Sequence[ProcoreInspectionProfile],
        *,
        preferred_procore_project_id: Optional[str] = None,
        ai_tiebreaker_fn: Optional[AnchorTiebreakerFn] = None,
    ) -> AnchorMatchDecision:
        candidates = _prefer_procore_project(list(procore_profiles), preferred_procore_project_id)
        if not candidates:
            return AnchorMatchDecision(
                markup_id=highlight.markup_id,
                matched_procore_inspection_id=None,
                procore_project_id=None,
                procore_inspection_name=None,
                procore_url=None,
                status="unmatched",
                confidence=None,
                method="none",
                reason="No Procore inspections available for this company/project.",
            )

        # Tier 1: Direct inspection number anchor
        if highlight.inspection_number:
            app_clean, app_digits = _normalize_number(highlight.inspection_number)
            exact = [
                c
                for c in candidates
                if c.inspection_number and _normalize_number(c.inspection_number)[0] == app_clean
            ]
            if len(exact) == 1:
                chosen = exact[0]
                return AnchorMatchDecision(
                    markup_id=highlight.markup_id,
                    matched_procore_inspection_id=chosen.procore_inspection_id,
                    procore_project_id=chosen.procore_project_id,
                    procore_inspection_name=chosen.name,
                    procore_url=chosen.procore_url,
                    status="matched",
                    confidence=0.99,
                    method="exact_number",
                    matched_anchors=(f"inspection_number:{highlight.inspection_number}",),
                    reason=f"Exact inspection number anchor match ({highlight.inspection_number}).",
                )

            if app_digits:
                by_digits = [
                    c
                    for c in candidates
                    if c.inspection_number
                    and _normalize_number(c.inspection_number)[1] == app_digits
                ]
                if len(by_digits) == 1:
                    chosen = by_digits[0]
                    return AnchorMatchDecision(
                        markup_id=highlight.markup_id,
                        matched_procore_inspection_id=chosen.procore_inspection_id,
                        procore_project_id=chosen.procore_project_id,
                        procore_inspection_name=chosen.name,
                        procore_url=chosen.procore_url,
                        status="matched",
                        confidence=0.94,
                        method="normalized_number",
                        matched_anchors=(f"inspection_number:{highlight.inspection_number}",),
                        reason=f"Normalized inspection number anchor match ({app_digits}).",
                    )

        # Tier 2: Multi-anchor spatial + semantic scoring
        scored: list[tuple[float, list[str], ProcoreInspectionProfile]] = []
        for cand in candidates:
            score, matched_anchors = score_anchor_overlap(highlight, cand)
            if score > 0:
                scored.append((score, matched_anchors, cand))

        scored.sort(key=lambda item: item[0], reverse=True)
        if scored:
            top_score, top_anchors, top_cand = scored[0]
            second_score = scored[1][0] if len(scored) > 1 else 0.0
            if top_score >= _ANCHOR_MATCH_THRESHOLD and (
                top_score - second_score >= _ANCHOR_CLEAR_MARGIN or len(scored) == 1
            ):
                return AnchorMatchDecision(
                    markup_id=highlight.markup_id,
                    matched_procore_inspection_id=top_cand.procore_inspection_id,
                    procore_project_id=top_cand.procore_project_id,
                    procore_inspection_name=top_cand.name,
                    procore_url=top_cand.procore_url,
                    status="matched",
                    confidence=top_score,
                    method="anchor_bridge",
                    matched_anchors=tuple(top_anchors),
                    reason=f"Matched via anchors: {', '.join(top_anchors)}.",
                )

        # Tier 3: Optional LLM tie-breaker
        tiebreaker = ai_tiebreaker_fn or _openai_anchor_tiebreaker
        top_pool = [item[2] for item in scored[:6]] if scored else candidates[:6]
        llm_pick = await tiebreaker(highlight, top_pool)
        if llm_pick:
            chosen_id, conf, reason = llm_pick
            chosen_cand = next(
                (c for c in candidates if str(c.procore_inspection_id) == str(chosen_id)),
                None,
            )
            if chosen_cand is not None:
                return AnchorMatchDecision(
                    markup_id=highlight.markup_id,
                    matched_procore_inspection_id=chosen_cand.procore_inspection_id,
                    procore_project_id=chosen_cand.procore_project_id,
                    procore_inspection_name=chosen_cand.name,
                    procore_url=chosen_cand.procore_url,
                    status="matched",
                    confidence=conf,
                    method="anchor_bridge_ai",
                    reason=reason,
                )

        if len(scored) >= 2 and scored[0][0] >= _ANCHOR_MATCH_THRESHOLD:
            return AnchorMatchDecision(
                markup_id=highlight.markup_id,
                matched_procore_inspection_id=None,
                procore_project_id=None,
                procore_inspection_name=None,
                procore_url=None,
                status="ambiguous",
                confidence=scored[0][0],
                method="anchor_bridge",
                matched_anchors=tuple(scored[0][1]),
                reason="Multiple Procore inspections matched with similar anchor scores.",
            )

        return AnchorMatchDecision(
            markup_id=highlight.markup_id,
            matched_procore_inspection_id=None,
            procore_project_id=None,
            procore_inspection_name=None,
            procore_url=None,
            status="unmatched",
            confidence=None,
            method="none",
            reason="No Procore inspection matched the highlight's anchors.",
        )

    def persist_decision(
        self,
        db: Session,
        highlight: HighlightAnchorProfile,
        decision: AnchorMatchDecision,
        *,
        commit: bool = True,
    ) -> InspectionProcoreLink:
        """Upsert ``InspectionProcoreLink`` for ``highlight.markup_id``."""
        link = (
            db.query(InspectionProcoreLink)
            .filter(InspectionProcoreLink.markup_id == highlight.markup_id)
            .first()
        )
        app_number = (
            highlight.inspection_number
            or decision.matched_procore_inspection_id
            or f"markup-{highlight.markup_id}"
        )
        if link is None:
            link = InspectionProcoreLink(
                project_id=highlight.project_id,
                drawing_id=highlight.drawing_id,
                markup_id=highlight.markup_id,
                app_inspection_number=app_number,
            )
            db.add(link)

        link.project_id = highlight.project_id
        link.drawing_id = highlight.drawing_id
        link.app_inspection_number = app_number
        link.procore_project_id = decision.procore_project_id
        link.procore_inspection_id = decision.matched_procore_inspection_id
        link.procore_inspection_name = decision.procore_inspection_name
        link.procore_url = decision.procore_url
        link.match_status = decision.status
        link.match_confidence = decision.confidence
        link.match_method = decision.method
        link.match_reason = decision.reason
        link.last_synced_at = _utcnow()

        if commit:
            db.commit()
            db.refresh(link)
        return link
