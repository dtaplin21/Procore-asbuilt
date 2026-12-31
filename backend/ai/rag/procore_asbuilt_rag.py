"""Unified Cross-System RAG pipeline indexing both Procore and Procore-Asbuilt context.

Indexes:
- Procore side: inspections/checklists (all general + custom fields, linked drawings,
  conforming/deficient status, attachment names) and extracted PDF attachment text.
- Procore-Asbuilt side: highlighted master-drawing inspection markups (inspection number,
  Pass/Fail, notes, sheet) and master drawing metadata/regions.

Provides hybrid retrieval combining:
1. Semantic cosine similarity via OpenAI ``text-embedding-3-small`` (when configured)
2. Lexical token overlap (always available even without an API key)
3. Exact / normalized inspection number boost (disambiguating shared ``#1`` numbers via
   trade, location, notes, and attachment text).
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Iterable, Optional, cast

import httpx
from sqlalchemy.orm import Session

from config import settings
from models.drawing_markup import DrawingMarkup
from models.models import Drawing, Project
from models.procore_inspection_link import ProcoreAccountInspection
from models.rag_document import RagDocument

logger = logging.getLogger(__name__)

EMBEDDING_MODEL = "text-embedding-3-small"
_TOKEN_RE = re.compile(r"[a-z0-9]+")

EmbedFn = Callable[[str], Awaitable[Optional[list[float]]]]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _tokenize(text: str) -> set[str]:
    return {t for t in _TOKEN_RE.findall(text.lower()) if len(t) >= 2 or t.isdigit()}


def _normalize_num(value: Optional[str]) -> tuple[str, Optional[str]]:
    if not value:
        return "", None
    cleaned = re.sub(r"[^A-Za-z0-9]", "", value).upper()
    digits = re.findall(r"\d+", value)
    numeric_core = ("".join(digits).lstrip("0") or "0") if digits else None
    return cleaned, numeric_core


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for x, y in zip(a, b):
        dot += x * y
        norm_a += x * x
        norm_b += y * y
    denom = math.sqrt(norm_a) * math.sqrt(norm_b)
    if denom == 0.0:
        return 0.0
    return dot / denom


async def _default_openai_embed(text: str) -> Optional[list[float]]:
    """Call the real OpenAI embeddings API. Key check lives here, not in the wrapper."""
    from errors import MissingAPIKey

    trimmed = text.strip()
    if not trimmed:
        return None
    api_key = settings.openai_api_key
    if not api_key:
        raise MissingAPIKey("OPENAI_API_KEY is not set")

    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(
            "https://api.openai.com/v1/embeddings",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": EMBEDDING_MODEL,
                "input": trimmed[:8000],
            },
        )
        resp.raise_for_status()
        data = resp.json()
    vec = data["data"][0]["embedding"]
    return [float(x) for x in vec] if isinstance(vec, list) else None


async def embed_text(
    text: str,
    *,
    embed_fn: Optional[EmbedFn] = None,
) -> Optional[list[float]]:
    """Compute an embedding vector using OpenAI, or the injected ``embed_fn`` fake."""
    from observability.degraded import with_ai_fallback

    if embed_fn is not None:
        return await embed_fn(text)

    async def _call() -> Optional[list[float]]:
        return await _default_openai_embed(text)

    return await with_ai_fallback(
        "rag_embeddings",
        _call,
        lambda: None,
        model=EMBEDDING_MODEL,
        message="Embedding search unavailable; using lexical ranking.",
    )


def _flatten_field_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (int, float, str)):
        return str(value).strip()
    if isinstance(value, dict):
        for key in ("name", "label", "title", "node_name", "full_name", "value"):
            if value.get(key):
                return str(value[key]).strip()
        return ", ".join(
            f"{k}: {_flatten_field_value(v)}" for k, v in value.items() if v is not None
        )
    if isinstance(value, list):
        parts = [_flatten_field_value(item) for item in value]
        return ", ".join(p for p in parts if p)
    return str(value).strip()


def extract_procore_as_built_required(raw: Optional[dict[str, Any]]) -> bool:
    """Detect whether a Procore inspection marks ``Document As-Built Required?`` as Yes/True."""
    if not isinstance(raw, dict):
        return False
    for key in ("document_as_built_required", "as_built_required"):
        val = raw.get(key)
        if val is True or str(val).strip().lower() in ("yes", "true", "1", "required"):
            return True
    custom_fields = raw.get("custom_fields")
    if isinstance(custom_fields, dict):
        for k, v in custom_fields.items():
            if "as_built" in k.lower() or "as-built" in k.lower() or "asbuilt" in k.lower():
                val = v.get("value") if isinstance(v, dict) else v
                if val is True or str(val).strip().lower() in ("yes", "true", "1", "required"):
                    return True
    return False


def build_procore_inspection_rag_text(
    inspection: ProcoreAccountInspection,
) -> tuple[str, dict[str, Any]]:
    """Build rich searchable text + metadata from a Procore inspection record."""
    raw = inspection.raw_json if isinstance(inspection.raw_json, dict) else {}
    lines: list[str] = [
        f"System: Procore",
        f"Project: {inspection.procore_project_name or inspection.procore_project_id}",
    ]
    if inspection.name:
        lines.append(f"Inspection Name: {inspection.name}")
    if inspection.inspection_number:
        lines.append(f"Inspection Number: {inspection.inspection_number}")
    if inspection.inspection_type:
        lines.append(f"Inspection Type: {inspection.inspection_type}")
    if inspection.status:
        lines.append(f"Status: {inspection.status}")

    for label, keys in (
        ("Trade", ("trade", "trade_name")),
        ("Location", ("location", "location_name")),
        ("Spec Section", ("spec_section", "specification_section")),
        ("Description", ("description",)),
        ("Created By", ("created_by",)),
        ("Linked Drawings", ("drawings", "linked_drawings")),
        ("Attachments", ("attachments",)),
    ):
        for key in keys:
            val = _flatten_field_value(raw.get(key))
            if val:
                lines.append(f"{label}: {val}")
                break

    custom_fields = raw.get("custom_fields")
    if isinstance(custom_fields, dict):
        for field_key, field_val in custom_fields.items():
            rendered = _flatten_field_value(
                field_val.get("value") if isinstance(field_val, dict) else field_val
            )
            if rendered:
                lines.append(f"{field_key}: {rendered}")

    as_built_req = extract_procore_as_built_required(raw)
    if as_built_req:
        lines.append("Document As-Built Required: Yes")

    metadata: dict[str, Any] = {
        "procore_account_inspection_id": inspection.id,
        "procore_project_id": inspection.procore_project_id,
        "procore_project_name": inspection.procore_project_name,
        "procore_inspection_id": inspection.procore_inspection_id,
        "procore_url": inspection.procore_url,
        "status": inspection.status,
        "inspection_type": inspection.inspection_type,
        "as_built_required": as_built_req,
    }
    return "\n".join(lines), metadata


async def upsert_rag_document(
    db: Session,
    *,
    company_id: int,
    project_id: Optional[int],
    source_system: str,
    entity_type: str,
    entity_id: str,
    title: Optional[str],
    inspection_number: Optional[str],
    content: str,
    metadata: dict[str, Any],
    embed_fn: Optional[EmbedFn] = None,
) -> RagDocument:
    """Upsert a RAG document, computing an embedding only when content changed."""
    content_hash = _sha256(content)
    now = _utcnow()

    row = (
        db.query(RagDocument)
        .filter(
            RagDocument.company_id == company_id,
            RagDocument.source_system == source_system,
            RagDocument.entity_type == entity_type,
            RagDocument.entity_id == entity_id,
        )
        .first()
    )

    needs_embed = row is None or row.content_hash != content_hash or row.embedding_json is None
    embedding: Optional[list[float]] = row.embedding_json if row is not None else None
    embedding_model: Optional[str] = row.embedding_model if row is not None else None

    if needs_embed:
        vec = await embed_text(content, embed_fn=embed_fn)
        if vec is not None:
            embedding = vec
            embedding_model = EMBEDDING_MODEL

    if row is None:
        row = RagDocument(
            company_id=company_id,
            project_id=project_id,
            source_system=source_system,
            entity_type=entity_type,
            entity_id=entity_id,
            title=title[:500] if title else None,
            inspection_number=inspection_number[:120] if inspection_number else None,
            content=content,
            metadata_json=metadata,
            embedding_json=embedding,
            embedding_model=embedding_model,
            content_hash=content_hash,
            updated_at=now,
        )
        db.add(row)
    else:
        row.project_id = project_id
        row.title = title[:500] if title else None
        row.inspection_number = inspection_number[:120] if inspection_number else None
        row.content = content
        row.metadata_json = metadata
        row.embedding_json = embedding
        row.embedding_model = embedding_model
        row.content_hash = content_hash
        row.updated_at = now

    db.flush()
    return row


async def index_procore_inspection(
    db: Session,
    inspection: ProcoreAccountInspection,
    *,
    project_id: Optional[int] = None,
    embed_fn: Optional[EmbedFn] = None,
) -> RagDocument:
    """Index a Procore inspection into the unified RAG store."""
    content, metadata = build_procore_inspection_rag_text(inspection)
    entity_id = f"{inspection.procore_project_id}:{inspection.procore_inspection_id}"
    return await upsert_rag_document(
        db,
        company_id=inspection.company_id,
        project_id=project_id,
        source_system="procore",
        entity_type="procore_inspection",
        entity_id=entity_id,
        title=inspection.name or f"Procore Inspection #{inspection.inspection_number or inspection.procore_inspection_id}",
        inspection_number=inspection.inspection_number,
        content=content,
        metadata=metadata,
        embed_fn=embed_fn,
    )


async def index_procore_attachment(
    db: Session,
    *,
    inspection: ProcoreAccountInspection,
    attachment_id: str,
    filename: str,
    extracted_text: str,
    project_id: Optional[int] = None,
    embed_fn: Optional[EmbedFn] = None,
) -> RagDocument:
    """Index a Procore inspection attachment (e.g., PDF report) into the unified RAG store."""
    content = (
        f"System: Procore Attachment\n"
        f"Parent Inspection: {inspection.name or inspection.procore_inspection_id}\n"
        f"Inspection Number: {inspection.inspection_number or 'unknown'}\n"
        f"Filename: {filename}\n"
        f"Attachment Content:\n{extracted_text.strip()[:6000]}"
    )
    metadata: dict[str, Any] = {
        "procore_account_inspection_id": inspection.id,
        "procore_project_id": inspection.procore_project_id,
        "procore_inspection_id": inspection.procore_inspection_id,
        "procore_url": inspection.procore_url,
        "attachment_id": attachment_id,
        "filename": filename,
    }
    entity_id = f"{inspection.procore_project_id}:{inspection.procore_inspection_id}:att:{attachment_id}"
    return await upsert_rag_document(
        db,
        company_id=inspection.company_id,
        project_id=project_id,
        source_system="procore",
        entity_type="procore_attachment",
        entity_id=entity_id,
        title=filename,
        inspection_number=inspection.inspection_number,
        content=content,
        metadata=metadata,
        embed_fn=embed_fn,
    )


async def index_asbuilt_highlight(
    db: Session,
    *,
    company_id: int,
    markup: DrawingMarkup,
    inspection_number: str,
    notes: str,
    project: Optional[Project] = None,
    drawing: Optional[Drawing] = None,
    embed_fn: Optional[EmbedFn] = None,
) -> RagDocument:
    """Index a Procore-Asbuilt master-drawing highlight into the unified RAG store."""
    project_id = cast(Optional[int], project.id) if project is not None else None
    project_name = cast(Optional[str], project.name) if project is not None else None
    drawing_name = cast(Optional[str], drawing.name) if drawing is not None else None

    content = (
        f"System: Procore-Asbuilt\n"
        f"Project: {project_name or 'unknown'}\n"
        f"Master Drawing: {drawing_name or f'Drawing #{markup.drawing_id}'} (page {markup.page})\n"
        f"Inspection Number: {inspection_number}\n"
        f"Result Status: {markup.status or 'unspecified'}\n"
        f"Inspector Notes: {notes or 'none'}"
    )
    metadata: dict[str, Any] = {
        "markup_id": markup.id,
        "drawing_id": markup.drawing_id,
        "page": markup.page,
        "status": markup.status,
        "color": markup.color,
        "inspection_number": inspection_number,
        "notes": notes,
        "project_name": project_name,
        "drawing_name": drawing_name,
    }
    return await upsert_rag_document(
        db,
        company_id=company_id,
        project_id=project_id,
        source_system="asbuilt",
        entity_type="asbuilt_highlight",
        entity_id=f"markup:{markup.id}",
        title=f"Asbuilt Highlight #{inspection_number}",
        inspection_number=inspection_number,
        content=content,
        metadata=metadata,
        embed_fn=embed_fn,
    )


@dataclass(frozen=True)
class RagHit:
    doc: RagDocument
    score: float
    vector_score: float
    lexical_score: float
    number_score: float


async def retrieve_rag_context(
    db: Session,
    *,
    company_id: int,
    query: str,
    inspection_number: Optional[str] = None,
    source_systems: Optional[Iterable[str]] = None,
    entity_types: Optional[Iterable[str]] = None,
    top_k: int = 8,
    embed_fn: Optional[EmbedFn] = None,
) -> list[RagHit]:
    """Hybrid retrieval across Procore and/or Procore-Asbuilt RAG documents."""
    q = db.query(RagDocument).filter(RagDocument.company_id == company_id)
    if source_systems:
        q = q.filter(RagDocument.source_system.in_(list(source_systems)))
    if entity_types:
        q = q.filter(RagDocument.entity_type.in_(list(entity_types)))

    docs = q.all()
    if not docs:
        return []

    query_tokens = _tokenize(f"{query} {inspection_number or ''}")
    q_alnum, q_num = _normalize_num(inspection_number)

    query_vec: Optional[list[float]] = None
    if any(d.embedding_json for d in docs):
        query_vec = await embed_text(
            f"{inspection_number or ''} {query}".strip(),
            embed_fn=embed_fn,
        )
        if query_vec is None:
            from observability.degraded import has_degraded_feature, mark_degraded

            if not has_degraded_feature("rag_embeddings"):
                mark_degraded(
                    "AI_DEGRADED",
                    "Embedding search unavailable; using lexical ranking.",
                    feature="rag_embeddings",
                    model=EMBEDDING_MODEL,
                    error_type="EmbeddingUnavailable",
                )

    hits: list[RagHit] = []
    for doc in docs:
        # 1. Semantic vector score
        vec_score = 0.0
        if query_vec and isinstance(doc.embedding_json, list):
            vec_score = max(0.0, cosine_similarity(query_vec, doc.embedding_json))

        # 2. Lexical token overlap score
        doc_tokens = _tokenize(f"{doc.title or ''} {doc.content}")
        lex_score = 0.0
        if query_tokens and doc_tokens:
            overlap = len(query_tokens & doc_tokens)
            lex_score = overlap / math.sqrt(len(query_tokens) * max(1, min(len(doc_tokens), 80)))
            lex_score = min(1.0, lex_score)

        # 3. Exact / normalized inspection number score
        num_score = 0.0
        if inspection_number and doc.inspection_number:
            d_alnum, d_num = _normalize_num(doc.inspection_number)
            if inspection_number.strip().lower() == doc.inspection_number.strip().lower():
                num_score = 1.0
            elif q_alnum and d_alnum and q_alnum == d_alnum:
                num_score = 0.9
            elif q_num and d_num and q_num == d_num:
                num_score = 0.8

        # Blend weights cleanly whether or not embeddings are present
        if query_vec:
            combined = 0.45 * vec_score + 0.30 * lex_score + 0.25 * num_score
        else:
            combined = 0.65 * lex_score + 0.35 * num_score

        if combined > 0.0 or num_score > 0.0:
            hits.append(
                RagHit(
                    doc=doc,
                    score=combined,
                    vector_score=vec_score,
                    lexical_score=lex_score,
                    number_score=num_score,
                )
            )

    hits.sort(key=lambda h: h.score, reverse=True)
    return hits[:top_k]
