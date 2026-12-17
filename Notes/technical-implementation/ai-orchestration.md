# AI Orchestration — Engineering Design Doc

| | |
|---|---|
| **Status** | Implemented (anchor bridge added 2026-12-16) |
| **Audience** | Backend, ML/AI, support |
| **Last updated** | 2026-12-16 |
| **Related docs** | [`error-handling.md`](./error-handling.md) (AI degradation), [`inspection_drawing_procore_pipline.md`](./inspection_drawing_procore_pipline.md), [`../inspection_location_agent_plan.md`](../inspection_location_agent_plan.md) |

This document describes every AI agent and orchestrator in the backend: what each one owns, what triggers it, how they hand data to each other, and how they fail. Read it before changing anything under `backend/ai/agents/` or `backend/ai/pipelines/*orchestrator*.py`.

---

## 1. Context and scope

Field Align has two AI problems that look similar but are separate:

1. **Placement**: an uploaded inspection document (PDF, photo) must be located on the project's master drawing. The output is a highlighted area (overlay) on the drawing.
2. **Linking**: a highlighted area on the master drawing must be tied to the matching inspection in the company's Procore account, with a link that opens that inspection in Procore. Mismatches between the two systems are then flagged.

Placement is handled by the **Inspection Location Agent** and two pipeline orchestrators. Linking is handled by the **Procore Inspection Agent**, the **three-agent anchor bridge**, and the **Discrepancy Agent**.

### Out of scope

- OCR and master-drawing indexing internals (see `services/drawing_index_run.py`). The agents consume the index; they do not build it.
- Client UI for overlays and links (see `DrawingViewer.tsx`, `inspection_highlight_banner.tsx`).

---

## 2. Inventory

| Component | File | Kind | Owns |
|-----------|------|------|------|
| Inspection Location Agent | [`ai/agents/inspection_location_agent.py`](../../backend/ai/agents/inspection_location_agent.py) | Agent | Placing evidence on the master drawing |
| Evidence Dossier | [`ai/agents/evidence_dossier.py`](../../backend/ai/agents/evidence_dossier.py) | Agent input builder | The case file the location agent reasons over |
| Agent tools | [`ai/agents/tools/pdf_investigation.py`](../../backend/ai/agents/tools/pdf_investigation.py), [`master_search.py`](../../backend/ai/agents/tools/master_search.py) | Tools | Following PDF links, rendering pages, searching the master by clue |
| Document Extraction Orchestrator | [`ai/pipelines/document_extraction_orchestrator.py`](../../backend/ai/pipelines/document_extraction_orchestrator.py) | Pipeline | Classifying documents and extracting clues |
| Location Match Orchestrator | [`ai/pipelines/location_match_orchestrator.py`](../../backend/ai/pipelines/location_match_orchestrator.py) | Pipeline | Generating location candidates by every method |
| Procore Inspection Agent | [`ai/agents/procore_inspection_agent.py`](../../backend/ai/agents/procore_inspection_agent.py) | Agent (facade) | Procore sync, RAG indexing, highlight-to-inspection linking |
| Field Drawing Agent | [`ai/agents/field_drawing_agent.py`](../../backend/ai/agents/field_drawing_agent.py) | Agent (bridge 1 of 3) | Understanding the master drawing around each highlight |
| Procore Project Agent | [`ai/agents/procore_project_agent.py`](../../backend/ai/agents/procore_project_agent.py) | Agent (bridge 2 of 3) | Understanding the company's Procore inspections |
| Inspection Anchor Bridge Agent | [`ai/agents/inspection_anchor_bridge_agent.py`](../../backend/ai/agents/inspection_anchor_bridge_agent.py) | Agent (bridge 3 of 3) | Matching the two views and writing the link |
| Anchor schemas | [`ai/agents/anchor_schemas.py`](../../backend/ai/agents/anchor_schemas.py) | Contract | Data shapes shared by the three bridge agents |
| Discrepancy Agent | [`ai/agents/discrepancy_agent.py`](../../backend/ai/agents/discrepancy_agent.py) | Agent | Flagging conflicts between Field Align and Procore |
| Cross-System RAG | [`ai/rag/procore_asbuilt_rag.py`](../../backend/ai/rag/procore_asbuilt_rag.py) | Shared store | Searchable index of Procore and Field Align inspection text |

---

## 3. System overview

```mermaid
flowchart TB
  subgraph placement [Placement: evidence onto the master drawing]
    Upload[Inspection upload] --> MatchJob["inspection_match job"]
    MatchJob --> ILA[InspectionLocationAgent]
    ILA --> Dossier[build_evidence_dossier]
    Dossier --> DocExtract[DocumentExtractionOrchestrator]
    ILA --> LocOrch[LocationMatchOrchestrator]
    ILA --> Overlay["DrawingOverlay / highlight"]
  end

  subgraph linking [Linking: highlight to Procore inspection]
    Triggers["OAuth connect, company switch, manual sync, 12h scheduler"] --> SyncJob["procore_inspection_sync job"]
    SyncJob --> PIA[ProcoreInspectionAgent]
    ViewLinks["GET /api/drawings/id/inspection-links"] --> Reconcile[reconcile_markup_link]
    PIA --> Reconcile
    Reconcile --> NumberMatch[Number match plus RAG plus AI matcher]
    NumberMatch -->|no match| Bridge
    subgraph Bridge [Three-agent anchor bridge]
      FDA[FieldDrawingAgent] --> IAB[InspectionAnchorBridgeAgent]
      PPA[ProcoreProjectAgent] --> IAB
    end
    NumberMatch --> Link[InspectionProcoreLink]
    Bridge --> Link
    PIA --> Disc[DiscrepancyAgent]
  end

  RAG[(Cross-System RAG)]
  PIA <--> RAG
  NumberMatch <--> RAG
  Disc <--> RAG
```

---

## 4. Placement pipeline

### 4.1 Trigger

An inspection upload enqueues an `inspection_match` job. The worker (`services/job_worker.py`) runs [`services/inspection_matching_jobs.py`](../../backend/services/inspection_matching_jobs.py), which calls `InspectionLocationAgent().run(...)`.

### 4.2 Inspection Location Agent flow

`InspectionLocationAgent.run(session, evidence_id, master_drawing_id, page, ...)`:

1. **Readiness gate.** If the master drawing index is not ready, persist `index_pending` and stop. Same if linked auxiliary drawings are still indexing.
2. **Build the dossier.** `build_evidence_dossier` gathers evidence text, extracted clues, linked auxiliary drawings, survey points, and candidate tiles. It calls the Document Extraction Orchestrator and, when `investigate=True`, the PDF investigation tool (up to `MAX_INVESTIGATION_STEPS = 8`).
3. **Generate candidates.** `generate_all_location_candidates` (Location Match Orchestrator) proposes locations using survey-point matching, landmark matching, clue-driven candidate tiles, region matching, and registration transforms.
4. **Filter anchors.** `partition_anchors` drops candidates without an eligible anchor. If none survive, persist `insufficient` with a rationale.
5. **Fuse scores.** `fuse_candidate_scores` ranks candidates; `apply_vision_to_fused_scores` re-ranks with the vision reasoner when a master rendition PNG exists.
6. **Pick and trace.** Choose the winner, trace the scope on the master sheet line (`resolve_master_sheet_line_scope`), and persist the overlay with `persist_agent_match_result`.

In strict placement mode (`placement_strict_enabled()`), failures raise `InspectionPlacementError` with a specific code (for example `INSPECTION_NO_CANDIDATES`). The job worker stores that code on the job row; see [`error-handling.md`](./error-handling.md) section 6.3.

### 4.3 Document Extraction Orchestrator

`run_document_extraction(session, file_id, content)` runs a fixed sequence:

```text
classify_document -> extract_universal_fields -> extract_type_specific_fields -> build_clues -> persist DocumentExtraction + DocumentClue
```

Low-confidence (`UNKNOWN`) classifications are added to the review queue. `classification_content` lets the caller classify on the base inspection text only, so a linked install drawing does not change the document type.

### 4.4 Location Match Orchestrator

Combines independent location methods into one candidate set with provenance, so the agent can explain which method found each candidate. It is deterministic; vision and LLM steps happen later in the agent.

---

## 5. Linking pipeline

### 5.1 Triggers

| Trigger | Entry point | Path |
|---------|-------------|------|
| Procore OAuth connect | `api/routes/procore_auth.py` | `try_enqueue_procore_inspection_sync` |
| Company switch | `api/routes/procore_auth.py` | `try_enqueue_procore_inspection_sync` |
| Manual Procore sync | `api/routes/procore.py` | `try_enqueue_procore_inspection_sync` |
| Manual inspection sync | `POST /api/procore/inspection-sync` | `run_procore_inspection_agent_sync` (inline) |
| Scheduler | `services/procore_sync_scheduler.py` | Re-enqueues when last sync is older than `PROCORE_SYNC_INTERVAL_HOURS` (default 12) |
| Viewing a drawing | `GET /api/drawings/{id}/inspection-links` | `reconcile_markup_link` for highlights that have no link yet, then the Discrepancy Agent |

Enqueue failures never block the user's request. They are logged through `run_side_effect` and recorded as `sync_status = enqueue_failed` on the Procore connection.

### 5.2 Procore Inspection Agent

`run_procore_inspection_agent_sync(db, company_id, ...)`:

1. **Sync.** `sync_procore_account_inspections` crawls Procore checklists/inspections into `ProcoreAccountInspection` and indexes inspections and attachments into the Cross-System RAG store.
2. **Reconcile.** `reconcile_company_inspection_links` calls `reconcile_markup_link` for every inspection highlight.
3. **Discrepancies.** `run_discrepancy_agent_for_company` runs last.

`reconcile_markup_link` accepts every inspection highlight, matching the client's `isInspectionHighlightMarkup`: structured `Inspected:{...}` labels and legacy plain `Inspected` labels (`parse_inspection_highlight`). For highlights **with** an inspection number it matches in this order:

1. **Inspection number.** Exact, then normalized digits (`match_inspection_number_to_procore`).
2. **RAG disambiguation.** Uses the Cross-System RAG store when several inspections share a number.
3. **AI matcher.** `_openai_match_inspection`, wrapped in `with_ai_fallback`.
4. **Three-agent anchor bridge.** Runs only if steps 1–3 found no match (section 5.3).

Highlights **without** an inspection number skip steps 1–3 and go straight to the anchor bridge. Their link stores a synthetic `app_inspection_number` of `markup-{id}`, and the bridge's own status (`matched`, `ambiguous`, or `unmatched`) and reason. The Discrepancy Agent titles these "Highlighted area (no inspection number)" instead of showing the synthetic ID. The client finds links by `markupId` first, so no client change is needed.

The result is upserted into `InspectionProcoreLink` with `procore_url`, `match_status`, `match_confidence`, `match_method`, and `match_reason`. The client renders `procore_url` as the "Open in Procore" link.

### 5.3 Three-agent anchor bridge

The bridge splits linking into three agents that each own one view of the world. They communicate only through the frozen dataclasses in [`anchor_schemas.py`](../../backend/ai/agents/anchor_schemas.py).

```mermaid
flowchart LR
  Markup[DrawingMarkup] --> FDA[FieldDrawingAgent]
  Index["Regions, text, landmarks, survey points"] --> FDA
  FDA --> HAP[HighlightAnchorProfile]
  PAI[ProcoreAccountInspection] --> PPA[ProcoreProjectAgent]
  PPA --> PIP[ProcoreInspectionProfile]
  HAP --> IAB[InspectionAnchorBridgeAgent]
  PIP --> IAB
  IAB --> AMD[AnchorMatchDecision]
  AMD --> Link[InspectionProcoreLink]
```

#### Shared contract

| Type | Produced by | Key fields |
|------|-------------|------------|
| `Anchor` | Both sides | `kind`, `value`, `normalized`, `weight` |
| `HighlightAnchorProfile` | Field Drawing Agent | `markup_id`, `bbox`, `inspection_number`, `inspection_type`, `notes`, `anchors` |
| `ProcoreInspectionProfile` | Procore Project Agent | `procore_inspection_id`, `inspection_number`, `name`, `procore_url`, `anchors` |
| `AnchorMatchDecision` | Bridge Agent | `status`, `confidence`, `method`, `matched_anchors`, `reason`, `procore_url` |

Anchor kinds and default weights:

| Kind | Weight | Example |
|------|--------|---------|
| `inspection_number` | 1.00 | `INSP-204` |
| `station` | 0.45 | `12+50` (normalized from `STA 12+50`) |
| `region` | 0.35 | `Level 2 North` |
| `landmark` | 0.30 | `MH-14`, `manhole` |
| `trade_type` | 0.25 | `Plumbing` |
| `text_label` | 0.20 | Nearby drawing text |
| `notes` | 0.15 | Free-text highlight notes |

#### Agent 1 — Field Drawing Agent

Builds one `HighlightAnchorProfile` per highlight (`build_highlight_anchor_profile`):

- Computes the highlight's bounding box from `points_json`.
- Parses the highlight label (`Inspected:{"inspectionNumber": ..., "notes": ...}`), type, and status.
- Collects everything on the same page within a 4% margin of the box: `DrawingRegion` labels and tags, `DrawingTextElement` text, `DrawingLandmark` types and labels, `DrawingSurveyPoint` stations and structure labels.
- Station numbers found in notes or nearby text become `station` anchors.

Index tables that do not exist (minimal test databases) are skipped instead of failing.

#### Agent 2 — Procore Project Agent

Builds one `ProcoreInspectionProfile` per cached Procore inspection (`build_procore_inspection_profile`) from its number, name, type, and `raw_json` fields: location/area/room/building, trade/spec section, description/notes, and structure/equipment. `inspect_procore_project(..., sync_from_procore=True)` refreshes the cache first.

#### Agent 3 — Inspection Anchor Bridge Agent

`match_highlight` decides in three tiers:

1. **Number.** Exact, then digits-only. Confidence 0.99 / 0.94.
2. **Anchor scoring.** `score_anchor_overlap` sums matching anchor weights, plus partial credit when a drawing anchor appears in the Procore inspection's text. Accept the top candidate when its score is at least **0.45** and leads the runner-up by at least **0.15** (or it is the only candidate). Method `anchor_bridge`.
3. **LLM tie-breaker.** Sends both profiles to the chat model (`settings.openai_chat_model`) and asks it to choose. Wrapped in `with_ai_fallback("procore_anchor_bridge", ...)`, so an outage falls back to deterministic results and marks the response degraded. Method `anchor_bridge_ai`.

If two candidates clear the threshold without a clear winner, the result is `ambiguous`; otherwise `unmatched`. `match_reason` lists the anchors that matched, for example `station:12+50, region:Level 2 North`.

### 5.4 Discrepancy Agent

`run_discrepancy_agent_for_company` compares linked pairs and writes `InspectionDiscrepancy` rows:

| Type | Meaning |
|------|---------|
| `status_mismatch` | Pass/Fail differs between Field Align and Procore |
| `missing_asbuilt` | Procore requires an as-built document but no highlight exists |
| `unmatched_in_procore` | A highlight's inspection number was not found in Procore |
| `notes_conflict` | AI found a factual contradiction between the two systems' notes |

Discrepancies are listed per drawing and per project and can be resolved through `POST /api/discrepancies/{id}/resolve`.

---

## 6. Models and AI calls

| Setting | Default | Used by |
|---------|---------|---------|
| `OPENAI_CHAT_MODEL` | `gpt-6.3-astra` | AI inspection matcher, anchor bridge tie-breaker, notes-conflict checker |
| `OPENAI_VISION_MODEL` | `gpt-6.3-astra` | Vision location reasoner, OpenAI vision OCR |
| `OPENAI_API_KEY` | none | Required for every AI call; without it, AI steps are skipped |

Every AI call is wrapped in `with_ai_fallback` (degrade and continue) or `with_ai_required` (fail with `AI_UNAVAILABLE`). Linking uses fallbacks only, so an OpenAI outage never blocks a sync; responses carry `meta.degraded` and `X-Degraded: AI_DEGRADED`. See [`error-handling.md`](./error-handling.md) section 6.4.

---

## 7. Known gaps

1. **Per-highlight queries.** The bridge builds each highlight profile with separate queries for regions, text, landmarks, and survey points. `FieldDrawingAgent.inspect_project_master_drawing` batches by drawing but still queries per markup. Large drawings may need page-level caching.
2. **Weights and thresholds are hand-tuned.** The 0.45 threshold and 0.15 margin have not been evaluated against labeled data. `backend/scripts/eval_location_match.py` covers placement, not linking.
3. **`gpt-6.3-astra` default.** Confirm the model name is available on the account. If OpenAI rejects it, every AI step degrades to deterministic matching.

---

## 8. Testing

| Area | Tests |
|------|-------|
| Location agent and strict placement | `test_inspection_location_agent.py`, `test_inspection_placement_strict.py` |
| Candidate generation | `test_location_match_orchestrator.py`, `test_location_match_candidates.py` |
| Document extraction | `test_document_extraction_orchestrator.py` |
| Procore sync and linking | `test_procore_inspection_agent.py`, `test_procore_rag_and_discrepancy_agent.py` |
| Anchor bridge | `test_three_agent_anchor_bridge.py` |
| AI degradation | `test_ai_degradation.py` |

```bash
cd backend
./venv/bin/python -m pytest tests/test_three_agent_anchor_bridge.py tests/test_procore_inspection_agent.py tests/test_inspection_location_agent.py -q
```

---

## 9. Playbooks

### A highlight shows "unmatched" in Procore

1. Check `InspectionProcoreLink.match_reason` and `match_method` for that `markup_id`.
2. Confirm the inspection exists in `ProcoreAccountInspection` for the company. If not, trigger `POST /api/procore/inspection-sync`.
3. If the highlight has no inspection number (`app_inspection_number` starts with `markup-`), only the anchor bridge can match it. Check that its notes or the drawing around it mention a station, region, landmark, or trade that the Procore inspection also mentions.
4. If the method is `anchor_bridge` with a low score, the drawing around the highlight may lack indexed regions or text. Check the master drawing index.

### Adding a new anchor kind

1. Add the kind to `AnchorKind` and `ANCHOR_DEFAULT_WEIGHTS` in `anchor_schemas.py`.
2. Emit it in both `field_drawing_agent.py` and `procore_project_agent.py`. An anchor only one side emits can never match.
3. Add a case to `test_three_agent_anchor_bridge.py`.

### Changing the model

Set `OPENAI_CHAT_MODEL` / `OPENAI_VISION_MODEL` in Render and `backend/.env`. No code change is needed.
