"""
Application settings via environment variables (Pydantic Settings).

Procore OAuth (and related) env keys read here — use the same values in the Procore app
registration (especially ``PROCORE_REDIRECT_URI``)::

    PROCORE_CLIENT_ID
    PROCORE_CLIENT_SECRET
    PROCORE_REDIRECT_URI    # must match authorize + token exchange redirect_uri exactly
    PROCORE_ENVIRONMENT     # production | sandbox

Frontend (post-OAuth browser redirect)::

    FRONTEND_PUBLIC_URL     # origin only, e.g. https://app.example.com

CORS (browser → API). For production set an explicit allowlist; when unset, only local dev
origins are used::

    CORS_ALLOW_ORIGINS      # comma-separated, e.g. https://app.example.com
                            # ``FRONTEND_PUBLIC_URL`` is merged in if not already listed.

``backend/services/procore_oauth`` uses ``settings.procore_*`` for authorize URL and token
exchange so redirect_uri is never hardcoded there.

Application environment::

    APP_ENV                     # development | production (production on Render)
    DATABASE_SSL_INSECURE_DEV   # optional; local dev only — skip Postgres TLS cert verification (cloud DB)
    DATABASE_DISABLE_SSL_FOR_LOCALHOST  # default true in dev — sslmode=disable for localhost DB (non-TLS Postgres)
    OPENAI_API_KEY              # API host only — required for inspection/GPT features (beta)
    OPENAI_CHAT_MODEL           # optional — defaults to gpt-6.3-astra
    OPENAI_VISION_MODEL         # optional — defaults to gpt-6.3-astra
    OCR_BACKEND                 # auto | tesseract | openai_vision (not openai_vision when DOCUMENT_AI_ENABLED)
    TESSERACT_CMD               # optional — path to tesseract binary when not on PATH

PDF link enrichment (hyperlinks in uploaded evidence PDFs)::

    PDF_LINK_FOLLOW_ENABLED         # default true — set false to skip link follow on upload
    PDF_LINK_FOLLOW_MAX_EXTERNAL    # max HTTP fetches per PDF (default 5)
    PDF_LINK_FOLLOW_ALLOWED_HOSTS   # comma-separated host suffixes; FRONTEND_PUBLIC_URL host is merged in

Master drawing auto-index::

    DRAWING_INDEX_ENABLED                  # default true — set false to skip auto-index jobs
    DRAWING_INDEX_TILE_SIZE_NORMALIZED     # fallback grid tile size as fraction of page (default 0.08)
    DRAWING_INDEX_MIN_CLUSTER_WORDS        # min words per OCR cluster for auto-regions (default 2)
    DRAWING_INDEX_OCR_MAX_PAGES            # max pages to OCR; 0 = all (default 0)
    DRAWING_INDEX_AUTO_REGION_MODE         # cluster | grid | hybrid (default cluster)
    DRAWING_INDEX_LEGEND_RECT              # optional x0,y0,x1,y1 title-block legend ROI for row clustering
    DRAWING_INDEX_LEGEND_CLUSTER_SOURCES   # comma-separated text element sources for legend rows
    DRAWING_INDEX_GUTTER_OCR_ENABLED       # supplemental deskew OCR on left gutter (e.g. HIGHWAY 24)
    DRAWING_INDEX_GUTTER_X_MAX             # gutter crop max x (fractional page)

Sheet digitization (optional symbol YOLO)::

    SYMBOL_DETECTOR_WEIGHTS_PATH           # path to .pt/.onnx weights; unset → symbols=[]
    SHEET_DIGITIZATION_ENABLED             # unset → true (set false to disable digitize after index)

Google Document AI (master drawing batch OCR — see Notes/ai google implementation.md)::

    GOOGLE_CLOUD_PROJECT                   # GCP project id
    DOCUMENT_AI_LOCATION                   # us | eu
    DOCUMENT_AI_PROCESSOR_ID               # full processor resource name (Phase 1)
    DOCUMENT_AI_GCS_INPUT_BUCKET           # batch input bucket name
    DOCUMENT_AI_GCS_OUTPUT_BUCKET          # batch output bucket name
    DOCUMENT_AI_ENABLED                    # default false — master index uses Doc AI when true
    DOCUMENT_AI_EVIDENCE_ENABLED           # default false — evidence PDF OCR via Doc AI batch
    DOCUMENT_AI_PARALLEL_TESSERACT         # default false — A/B Tesseract alongside Doc AI
    DOCUMENT_AI_BATCH_TIMEOUT_SECONDS      # batch LRO wait during index (default 3600)
    DOCUMENT_AI_GROUNDING_ENABLED          # legend exemplar grounding (default false)
    DOCUMENT_AI_GROUNDING_MIN_CONFIDENCE   # persist threshold (default 0.5)
    DOCUMENT_AI_GROUNDING_TEMPLATE_THRESHOLD  # OpenCV matchTemplate (default 0.55)
    GOOGLE_APPLICATION_CREDENTIALS         # read by google-cloud libs; not stored in Settings
"""

import os
from pathlib import Path
from urllib.parse import urlparse

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Any, Literal, Optional


class Settings(BaseSettings):
    # Use psycopg v3 driver by default (matches requirements.txt: psycopg[binary])
    database_url: str = "postgresql+psycopg://user:password@localhost:5432/procore_int"
    procore_client_id: Optional[str] = None
    procore_client_secret: Optional[str] = None
    procore_redirect_uri: str = "http://localhost:2000/api/procore/oauth/callback"
    #: SPA origin for redirects after OAuth (path /settings is appended in procore_auth).
    frontend_public_url: str = Field(
        default="http://localhost:5173",
        description="Browser-accessible frontend origin (no path), e.g. https://app.example.com",
    )
    #: Comma-separated browser origins allowed for CORS. Empty → local dev defaults only.
    cors_allow_origins: str = Field(
        default="",
        description="Comma-separated origins (e.g. https://app.example.com). Empty uses built-in localhost list.",
    )
    # Sandbox Developer Portal apps must use login-sandbox + sandbox API, not production hosts.
    procore_environment: Literal["production", "sandbox"] = "production"
    procore_sync_interval_hours: float = Field(
        default=12.0,
        ge=0.5,
        description="PROCORE_SYNC_INTERVAL_HOURS — how often the AI agent re-scans Procore accounts (default 12h = twice daily)",
    )
    anthropic_api_key: Optional[str] = None
    #: Required on the API host for inspection mapping / GPT calls (set ``OPENAI_API_KEY`` in env or ``backend/.env``).
    openai_api_key: Optional[str] = Field(default=None, description="OPENAI_API_KEY")
    #: Chat model for inspection pipeline (optional). Env: ``OPENAI_CHAT_MODEL``.
    openai_chat_model: str = Field(default="gpt-6.3-astra", description="OPENAI_CHAT_MODEL")
    #: Vision model for OCR / image understanding (optional). Env: ``OPENAI_VISION_MODEL``.
    openai_vision_model: str = Field(default="gpt-6.3-astra", description="OPENAI_VISION_MODEL")
    #: OCR provider selection. Env: ``OCR_BACKEND``.
    ocr_backend: Literal["auto", "tesseract", "openai_vision"] = Field(
        default="auto",
        description="OCR_BACKEND",
    )
    #: Path to tesseract binary when not on PATH. Env: ``TESSERACT_CMD``.
    tesseract_cmd: Optional[str] = Field(default=None, description="TESSERACT_CMD")
    redis_url: Optional[str] = None
    #: ``development`` | ``production`` — use ``production`` on Render. Gates dev-only DB TLS workarounds.
    app_env: str = Field(default="development", description="APP_ENV")
    #: Application sign-in gate. true requires a session before any product API.
    #: AUTH_REQUIRED=false is only for local beta and the existing test suite.
    #: It does not require Procore.
    auth_required: bool = Field(default=True, description="AUTH_REQUIRED")
    #: Signs the session cookie and OAuth state. Set SESSION_SECRET in production.
    session_secret: str = Field(default="dev-session-secret", description="SESSION_SECRET")
    #: DEV ONLY: skip Postgres server certificate verification (fixes some macOS/Python↔cloud DB TLS issues).
    #: Forced off when ``app_env`` is ``production``. Never enable on deployed API.
    database_ssl_insecure_dev: bool = Field(default=False, description="DATABASE_SSL_INSECURE_DEV")
    #: When ``APP_ENV`` is not ``production`` and ``DATABASE_URL`` host is localhost (or unix socket),
    #: pass ``sslmode=disable`` so non-TLS local Postgres works. Set false if you use an SSH tunnel
    #: to a remote DB and the URL points at ``127.0.0.1``. Env: ``DATABASE_DISABLE_SSL_FOR_LOCALHOST``.
    database_disable_ssl_for_localhost: bool = Field(
        default=True,
        description="DATABASE_DISABLE_SSL_FOR_LOCALHOST",
    )
    #: Follow hyperlinks embedded in uploaded evidence PDFs. Env: ``PDF_LINK_FOLLOW_ENABLED``.
    pdf_link_follow_enabled: bool = Field(default=True, description="PDF_LINK_FOLLOW_ENABLED")
    #: Max external HTTP fetches per PDF upload. Env: ``PDF_LINK_FOLLOW_MAX_EXTERNAL``.
    pdf_link_follow_max_external: int = Field(default=5, description="PDF_LINK_FOLLOW_MAX_EXTERNAL")
    #: Max external link fetches during match-time PDF investigation. Env: ``PDF_LINK_FOLLOW_MAX_EXTERNAL_MATCH``.
    pdf_link_follow_max_external_match: int = Field(
        default=20,
        description="PDF_LINK_FOLLOW_MAX_EXTERNAL_MATCH",
    )
    pdf_link_merge_word_budget: int = Field(
        default=6000,
        description="PDF_LINK_MERGE_WORD_BUDGET",
    )
    pdf_link_merge_word_budget_match: int = Field(
        default=30_000,
        description="PDF_LINK_MERGE_WORD_BUDGET_MATCH",
    )
    #: Max nested hyperlink depth when following PDF links. Env: ``PDF_LINK_FOLLOW_MAX_DEPTH``.
    pdf_link_follow_max_depth: int = Field(default=2, description="PDF_LINK_FOLLOW_MAX_DEPTH")
    #: Comma-separated allowed host suffixes for external link fetch. Env: ``PDF_LINK_FOLLOW_ALLOWED_HOSTS``.
    pdf_link_follow_allowed_hosts: str = Field(
        default="procore.com,sandbox.procore.com,amazonaws.com",
        description="PDF_LINK_FOLLOW_ALLOWED_HOSTS",
    )
    #: Max bytes per external link response (Procore attachment PDFs). Env: ``PDF_LINK_FOLLOW_MAX_RESPONSE_BYTES``.
    pdf_link_follow_max_response_bytes: int = Field(
        default=20 * 1024 * 1024,
        description="PDF_LINK_FOLLOW_MAX_RESPONSE_BYTES",
    )
    #: Max PDF pages to OCR per followed link; ``0`` = all pages. Env: ``PDF_LINK_FOLLOW_OCR_MAX_PAGES``.
    pdf_link_follow_ocr_max_pages: int = Field(
        default=0,
        description="PDF_LINK_FOLLOW_OCR_MAX_PAGES",
    )
    #: Run OpenAI vision OCR on each page when following PDF links. Env: ``PDF_LINK_FOLLOW_PAGE_VISION_ENABLED``.
    pdf_link_follow_page_vision_enabled: bool = Field(
        default=True,
        description="PDF_LINK_FOLLOW_PAGE_VISION_ENABLED",
    )
    #: Use the same ``extract_drawing_document`` / index stack as masters for inspection PDFs and linked attachments. Env: ``INSPECTION_INDEX_ALIGN_WITH_MASTER``.
    inspection_index_align_with_master: bool = Field(
        default=True,
        description="INSPECTION_INDEX_ALIGN_WITH_MASTER",
    )
    #: Fail inspection match when placement would use fallbacks (no synthetic anchors / relaxed sheet lines).
    #: Unset env defaults to ``false``. Env: ``INSPECTION_PLACEMENT_STRICT``.
    inspection_placement_strict: Optional[bool] = Field(
        default=None,
        description="INSPECTION_PLACEMENT_STRICT",
    )

    #: Enable master drawing auto-index jobs. Env: ``DRAWING_INDEX_ENABLED``.
    drawing_index_enabled: bool = Field(default=True, description="DRAWING_INDEX_ENABLED")
    #: Fallback grid tile size as fraction of page width/height. Env: ``DRAWING_INDEX_TILE_SIZE_NORMALIZED``.
    drawing_index_tile_size_normalized: float = Field(
        default=0.08,
        description="DRAWING_INDEX_TILE_SIZE_NORMALIZED",
    )
    #: Min OCR words per cluster when building auto-regions. Env: ``DRAWING_INDEX_MIN_CLUSTER_WORDS``.
    drawing_index_min_cluster_words: int = Field(
        default=2,
        description="DRAWING_INDEX_MIN_CLUSTER_WORDS",
    )
    #: Max pages to OCR during index; ``0`` = all pages. Env: ``DRAWING_INDEX_OCR_MAX_PAGES``.
    drawing_index_ocr_max_pages: int = Field(
        default=0,
        description="DRAWING_INDEX_OCR_MAX_PAGES",
    )
    #: Auto-region strategy: ``cluster``, ``grid``, or ``hybrid``. Env: ``DRAWING_INDEX_AUTO_REGION_MODE``.
    drawing_index_auto_region_mode: Literal["cluster", "grid", "hybrid"] = Field(
        default="cluster",
        description="DRAWING_INDEX_AUTO_REGION_MODE",
    )
    #: Fractional ``x0,y0,x1,y1`` for title-block legend row clustering (Step 2a). Env: ``DRAWING_INDEX_LEGEND_RECT``.
    drawing_index_legend_rect: Optional[str] = Field(
        default=None,
        description="DRAWING_INDEX_LEGEND_RECT",
    )
    #: Comma-separated ``DrawingTextElement.source`` values for legend row clustering. Env: ``DRAWING_INDEX_LEGEND_CLUSTER_SOURCES``.
    drawing_index_legend_cluster_sources: Optional[str] = Field(
        default="native_pdf,document_ai",
        description="DRAWING_INDEX_LEGEND_CLUSTER_SOURCES",
    )
    #: Run gutter-band Tesseract with deskew for vertical labels (e.g. HIGHWAY 24). Env: ``DRAWING_INDEX_GUTTER_OCR_ENABLED``.
    drawing_index_gutter_ocr_enabled: bool = Field(
        default=True,
        description="DRAWING_INDEX_GUTTER_OCR_ENABLED",
    )
    #: Left gutter max x (fractional page) for supplemental OCR. Env: ``DRAWING_INDEX_GUTTER_X_MAX``.
    drawing_index_gutter_x_max: float = Field(
        default=0.15,
        description="DRAWING_INDEX_GUTTER_X_MAX",
    )
    drawing_index_gutter_y_min: float = Field(
        default=0.05,
        description="DRAWING_INDEX_GUTTER_Y_MIN",
    )
    drawing_index_gutter_y_max: float = Field(
        default=0.95,
        description="DRAWING_INDEX_GUTTER_Y_MAX",
    )
    #: Fractional ROI for vertical-stack phrase merge on Document AI (e.g. plan-edge HIGHWAY 24). Env: ``DRAWING_INDEX_VERTICAL_PHRASE_RECT``.
    drawing_index_vertical_phrase_rect: Optional[str] = Field(
        default="0.65,0.60,0.72,0.80",
        description="DRAWING_INDEX_VERTICAL_PHRASE_RECT",
    )

    #: Optional YOLO weights for sheet symbol detection (S-2). Env: ``SYMBOL_DETECTOR_WEIGHTS_PATH``.
    #: When unset/missing, ``detect_symbols`` returns [] and digitization continues without symbols.
    symbol_detector_weights_path: Optional[str] = Field(
        default=None,
        description="SYMBOL_DETECTOR_WEIGHTS_PATH",
    )
    #: After successful OCR index, optionally run ``digitize_drawing_page`` (D-2).
    #: Unset env defaults to ``true`` (run digitize after OCR index). Env: ``SHEET_DIGITIZATION_ENABLED``.
    sheet_digitization_enabled: Optional[bool] = Field(
        default=None,
        description="SHEET_DIGITIZATION_ENABLED",
    )

    #: Uploaded drawings/evidence/renditions storage backend: ``local`` or ``gcs``. Env: ``STORAGE_BACKEND``.
    storage_backend: Literal["local", "gcs"] = Field(
        default="local",
        description="STORAGE_BACKEND",
    )
    #: GCS bucket name for uploaded drawings, renditions, and evidence when ``STORAGE_BACKEND=gcs``. Env: ``GCS_UPLOADS_BUCKET``.
    gcs_uploads_bucket: Optional[str] = Field(
        default=None,
        description="GCS_UPLOADS_BUCKET",
    )

    #: GCP project for Document AI batch OCR. Env: ``GOOGLE_CLOUD_PROJECT``.
    google_cloud_project: Optional[str] = Field(default=None, description="GOOGLE_CLOUD_PROJECT")
    #: Document AI regional endpoint location. Env: ``DOCUMENT_AI_LOCATION``.
    document_ai_location: Literal["us", "eu"] = Field(
        default="us",
        description="DOCUMENT_AI_LOCATION",
    )
    #: Full processor resource name from one-time create. Env: ``DOCUMENT_AI_PROCESSOR_ID``.
    document_ai_processor_id: Optional[str] = Field(
        default=None,
        description="DOCUMENT_AI_PROCESSOR_ID",
    )
    #: GCS bucket for batch input PDFs (bucket name only). Env: ``DOCUMENT_AI_GCS_INPUT_BUCKET``.
    document_ai_gcs_input_bucket: Optional[str] = Field(
        default=None,
        description="DOCUMENT_AI_GCS_INPUT_BUCKET",
    )
    #: GCS bucket for batch output JSON. Env: ``DOCUMENT_AI_GCS_OUTPUT_BUCKET``.
    document_ai_gcs_output_bucket: Optional[str] = Field(
        default=None,
        description="DOCUMENT_AI_GCS_OUTPUT_BUCKET",
    )
    #: Use Document AI for master drawing OCR leg (requires batch module + indexer wiring). Env: ``DOCUMENT_AI_ENABLED``.
    document_ai_enabled: bool = Field(default=False, description="DOCUMENT_AI_ENABLED")
    #: Use Document AI batch OCR for evidence / linked PDFs (``extract_document*``). Env: ``DOCUMENT_AI_EVIDENCE_ENABLED``.
    document_ai_evidence_enabled: bool = Field(
        default=False,
        description="DOCUMENT_AI_EVIDENCE_ENABLED",
    )
    #: When Doc AI is on, also run Tesseract for merge A/B. Env: ``DOCUMENT_AI_PARALLEL_TESSERACT``.
    document_ai_parallel_tesseract: bool = Field(
        default=False,
        description="DOCUMENT_AI_PARALLEL_TESSERACT",
    )
    #: Max seconds to wait on Document AI batch LRO during master index. Env: ``DOCUMENT_AI_BATCH_TIMEOUT_SECONDS``.
    document_ai_batch_timeout_seconds: float = Field(
        default=3600.0,
        description="DOCUMENT_AI_BATCH_TIMEOUT_SECONDS",
    )
    #: Run legend exemplar grounding (Doc AI words + template match). Env: ``DOCUMENT_AI_GROUNDING_ENABLED``.
    document_ai_grounding_enabled: bool = Field(
        default=False,
        description="DOCUMENT_AI_GROUNDING_ENABLED",
    )
    #: Minimum hit confidence to persist. Env: ``DOCUMENT_AI_GROUNDING_MIN_CONFIDENCE``.
    document_ai_grounding_min_confidence: float = Field(
        default=0.5,
        description="DOCUMENT_AI_GROUNDING_MIN_CONFIDENCE",
    )
    #: OpenCV ``matchTemplate`` threshold (TM_CCOEFF_NORMED). Env: ``DOCUMENT_AI_GROUNDING_TEMPLATE_THRESHOLD``.
    document_ai_grounding_template_threshold: float = Field(
        default=0.55,
        description="DOCUMENT_AI_GROUNDING_TEMPLATE_THRESHOLD",
    )
    #: Service account JSON path for google-cloud-* (also read from shell env). Env: ``GOOGLE_APPLICATION_CREDENTIALS``.
    google_application_credentials: Optional[str] = Field(
        default=None,
        description="GOOGLE_APPLICATION_CREDENTIALS",
    )

    # In some environments (CI, sandboxes), extra env vars may be present.
    # Ignore unknown keys instead of erroring at import time.
    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=False,
        extra="ignore",
    )

    @field_validator("openai_chat_model", "openai_vision_model", mode="before")
    @classmethod
    def _strip_openai_model(cls, v: object) -> object:
        if isinstance(v, str):
            s = v.strip()
            return s if s else "gpt-6.3-astra"
        return v

    @field_validator("ocr_backend", mode="before")
    @classmethod
    def _normalize_ocr_backend(cls, v: object) -> object:
        if isinstance(v, str):
            return v.strip().lower()
        return v

    @field_validator("drawing_index_auto_region_mode", mode="before")
    @classmethod
    def _normalize_drawing_index_auto_region_mode(cls, v: object) -> object:
        if isinstance(v, str):
            return v.strip().lower()
        return v

    @field_validator("tesseract_cmd", mode="before")
    @classmethod
    def _empty_tesseract_cmd_to_none(cls, v: object) -> object:
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @field_validator("openai_api_key", mode="before")
    @classmethod
    def _empty_openai_key_to_none(cls, v: object) -> object:
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @field_validator("symbol_detector_weights_path", mode="before")
    @classmethod
    def _empty_symbol_weights_to_none(cls, v: object) -> object:
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @field_validator(
        "google_cloud_project",
        "document_ai_processor_id",
        "document_ai_gcs_input_bucket",
        "document_ai_gcs_output_bucket",
        mode="before",
    )
    @classmethod
    def _empty_document_ai_str_to_none(cls, v: object) -> object:
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @field_validator("document_ai_location", mode="before")
    @classmethod
    def _normalize_document_ai_location(cls, v: object) -> object:
        if isinstance(v, str):
            return v.strip().lower()
        return v

    @field_validator("database_url", mode="before")
    @classmethod
    def _ensure_psycopg3_driver_scheme(cls, v: object) -> object:
        """
        SQLAlchemy uses psycopg2 for plain postgresql:// URLs. This project ships psycopg v3
        only (psycopg[binary]). Render and other hosts often supply postgres:// or
        postgresql:// — rewrite so create_engine loads psycopg3 without psycopg2.
        """
        if not isinstance(v, str):
            return v
        s = v.strip()
        if s.startswith("postgresql+psycopg://"):
            return s
        if s.startswith("postgres://"):
            return "postgresql+psycopg://" + s[len("postgres://") :]
        if s.startswith("postgresql://"):
            return "postgresql+psycopg://" + s[len("postgresql://") :]
        return s

    @field_validator("app_env", mode="before")
    @classmethod
    def _normalize_app_env(cls, v: object) -> object:
        if isinstance(v, str):
            return v.strip().lower()
        return v

    @model_validator(mode="after")
    def _never_insecure_db_ssl_in_production(self) -> "Settings":
        if self.app_env == "production" and self.database_ssl_insecure_dev:
            object.__setattr__(self, "database_ssl_insecure_dev", False)
        return self

    @model_validator(mode="after")
    def _default_inspection_placement_strict(self) -> "Settings":
        if self.inspection_placement_strict is None:
            object.__setattr__(self, "inspection_placement_strict", False)
        return self

    @model_validator(mode="after")
    def _default_sheet_digitization_enabled(self) -> "Settings":
        if self.sheet_digitization_enabled is None:
            object.__setattr__(self, "sheet_digitization_enabled", True)
        return self

    @field_validator("storage_backend", mode="before")
    @classmethod
    def _normalize_storage_backend(cls, v: object) -> object:
        if isinstance(v, str):
            s = v.strip().lower()
            return s if s else "local"
        return v

    @field_validator("gcs_uploads_bucket", mode="before")
    @classmethod
    def _empty_gcs_uploads_bucket_to_none(cls, v: object) -> object:
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @model_validator(mode="after")
    def _require_gcs_uploads_bucket(self) -> "Settings":
        if self.storage_backend == "gcs":
            if not self.gcs_uploads_bucket and self.document_ai_gcs_input_bucket:
                object.__setattr__(self, "gcs_uploads_bucket", self.document_ai_gcs_input_bucket)
            if not self.gcs_uploads_bucket:
                raise ValueError(
                    "STORAGE_BACKEND=gcs requires GCS_UPLOADS_BUCKET (or DOCUMENT_AI_GCS_INPUT_BUCKET) "
                    "to be set (bucket name only, no gs://)."
                )
        return self

    @model_validator(mode="after")
    def _reject_openai_vision_ocr_with_document_ai(self) -> "Settings":
        """Master index uses Document AI when enabled; OpenAI vision OCR is for evidence only."""
        if self.document_ai_enabled and self.ocr_backend == "openai_vision":
            raise ValueError(
                "OCR_BACKEND=openai_vision cannot be used with DOCUMENT_AI_ENABLED=true. "
                "Set OCR_BACKEND to auto or tesseract (evidence/linked PDFs). "
                "Master drawings use Document AI batch OCR."
            )
        return self

    @field_validator("google_application_credentials", mode="before")
    @classmethod
    def _strip_google_application_credentials(cls, v: object) -> object:
        if isinstance(v, str):
            s = v.strip()
            return s if s else None
        return v

    @model_validator(mode="after")
    def _apply_google_application_credentials(self) -> "Settings":
        """Expose credentials path to google-cloud client libraries (ADC)."""
        path = self.google_application_credentials
        if path:
            resolved = str(Path(path).expanduser().resolve())
            os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = resolved
        return self

    @field_validator("procore_environment", mode="before")
    @classmethod
    def _normalize_procore_environment(cls, v: object) -> object:
        if isinstance(v, str):
            return v.strip().lower()
        return v


settings = Settings()

DEV_SESSION_SECRET = "dev-session-secret"


def assert_production_ready(cfg: Optional[Settings] = None) -> None:
    """Refuse to boot a production process with an open gate or local-only files."""
    s = cfg or settings
    if s.app_env != "production":
        return
    problems: list[str] = []
    if not s.auth_required:
        problems.append("AUTH_REQUIRED=true")
    if not (s.session_secret or "").strip() or s.session_secret == DEV_SESSION_SECRET:
        problems.append("a non-default SESSION_SECRET")
    if s.storage_backend != "gcs":
        problems.append("STORAGE_BACKEND=gcs")
    if problems:
        raise RuntimeError(
            "APP_ENV=production requires " + ", ".join(problems) + "."
        )


def _database_host_is_local_loopback(database_url: str) -> bool:
    """True when ``DATABASE_URL`` targets this machine (non-TLS Docker/Homebrew Postgres)."""
    u = database_url.strip()
    if u.startswith("postgresql+psycopg://"):
        u = "postgresql://" + u[len("postgresql+psycopg://") :]
    elif u.startswith("postgres://"):
        u = "postgresql://" + u[len("postgres://") :]
    try:
        parsed = urlparse(u)
    except Exception:
        return False
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return True
    return host in ("localhost", "127.0.0.1", "::1")


def sqlalchemy_connect_args(s: Optional[Settings] = None) -> dict[str, Any]:
    """
    Extra arguments for SQLAlchemy/psycopg ``create_engine(connect_args=...)``.

    In **development**, when the DB host is localhost (or unix-socket style URL) and
    ``DATABASE_DISABLE_SSL_FOR_LOCALHOST`` is true (default), ``sslmode=disable`` is set so
    typical local Postgres without TLS does not fail with "SSL was required".

    When ``DATABASE_SSL_INSECURE_DEV=true`` and ``APP_ENV`` is not ``production`` (and the
    localhost shortcut above did not apply), TLS is still used but server certificate
    verification is skipped — for local dev against **cloud** Postgres when verification fails.

    Psycopg turns connection kwargs into a libpq conninfo string. ``ssl_context`` is not a libpq
    keyword and does not disable verification in this stack; use libpq's ``sslrootcert`` instead.
    """
    cfg = s or settings
    if cfg.app_env != "production" and cfg.database_disable_ssl_for_localhost:
        if _database_host_is_local_loopback(cfg.database_url):
            return {"sslmode": "disable"}
    if cfg.app_env == "production" or not cfg.database_ssl_insecure_dev:
        return {}
    return {
        # Override URL modes like verify-full / verify-ca from managed providers.
        "sslmode": "require",
        # Stops libpq from loading a root CA (including ~/.postgresql/root.crt), so `require`
        # stays "encrypt only" per Table 32.1 in the libpq SSL docs. Requires modern libpq (e.g. PG16+).
        "sslrootcert": "disable",
    }


_DEV_CORS_ORIGINS = [
    "http://localhost:5173",
    "http://localhost:2000",
    "http://127.0.0.1:5173",
    "http://127.0.0.1:2000",
]

_CAPACITOR_CORS_ORIGINS = (
    "capacitor://localhost",
    "https://localhost",
)

_LOCAL_API_HOSTS = {"localhost", "127.0.0.1", "::1"}


def local_request_origins() -> list[str]:
    """Browser and Capacitor origins that may call a local API host."""
    return list(_DEV_CORS_ORIGINS) + list(_CAPACITOR_CORS_ORIGINS)


def request_host_is_local(host: str) -> bool:
    name = host.split("%", 1)[0].strip().lower()
    if name.startswith("[") and "]" in name:
        name = name[1 : name.index("]")]
    elif name.count(":") == 1:
        name = name.split(":", 1)[0]
    return name in _LOCAL_API_HOSTS


def cors_allowed_origins() -> list[str]:
    """
    Origins for FastAPI CORSMiddleware.

    If ``CORS_ALLOW_ORIGINS`` is set, only those entries are used (comma-separated), plus
    ``FRONTEND_PUBLIC_URL`` and Capacitor mobile shell origins if missing. If unset, the
    local development list is used.
    """
    raw = settings.cors_allow_origins.strip()
    if raw:
        origins = [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]
    else:
        origins = list(_DEV_CORS_ORIGINS)
    front = settings.frontend_public_url.strip().rstrip("/")
    if front and front not in origins:
        origins.append(front)
    for cap_origin in _CAPACITOR_CORS_ORIGINS:
        if cap_origin not in origins:
            origins.append(cap_origin)
    return origins


def pdf_link_follow_allowed_host_suffixes(s: Optional[Settings] = None) -> tuple[str, ...]:
    """
    Host suffixes allowed for external PDF link fetch.

    Parses ``PDF_LINK_FOLLOW_ALLOWED_HOSTS`` (comma-separated) and merges built-in /
    frontend hosts when not already listed.
    """
    cfg = s or settings
    suffixes: list[str] = []
    raw = cfg.pdf_link_follow_allowed_hosts.strip()
    if raw:
        suffixes.extend(part.strip().lower() for part in raw.split(",") if part.strip())
    for extra in ("amazonaws.com",):
        if extra not in suffixes:
            suffixes.append(extra)
    try:
        front_host = (urlparse(cfg.frontend_public_url.strip()).hostname or "").lower()
    except Exception:
        front_host = ""
    if front_host and front_host not in suffixes:
        suffixes.append(front_host)
    return tuple(suffixes)


def procore_authorization_url() -> str:
    if settings.procore_environment == "sandbox":
        return "https://login-sandbox.procore.com/oauth/authorize"
    return "https://login.procore.com/oauth/authorize"


def procore_token_url() -> str:
    if settings.procore_environment == "sandbox":
        return "https://login-sandbox.procore.com/oauth/token"
    return "https://login.procore.com/oauth/token"


def procore_api_base_url() -> str:
    if settings.procore_environment == "sandbox":
        return "https://sandbox.procore.com"
    return "https://api.procore.com"


def procore_web_base_url() -> str:
    if settings.procore_environment == "sandbox":
        return "https://sandbox.procore.com"
    return "https://app.procore.com"


def document_ai_configured(s: Optional[Settings] = None) -> bool:
    """True when required Document AI env vars are set (independent of ``DOCUMENT_AI_ENABLED``)."""
    cfg = s or settings
    return bool(
        cfg.google_cloud_project
        and cfg.document_ai_processor_id
        and cfg.document_ai_gcs_input_bucket
        and cfg.document_ai_gcs_output_bucket
    )

