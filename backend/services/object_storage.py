"""Shared object storage (GCS) with local read-through cache for uploads and renditions.

When ``STORAGE_BACKEND=local`` (default), all operations are no-ops and callers use
``UPLOAD_ROOT`` directly.

When ``STORAGE_BACKEND=gcs``, writes mirror to ``gs://<GCS_UPLOADS_BUCKET>/<storage_key>``
and reads download from GCS into the local cache path on demand so separate API and
worker containers (e.g. Render) share the same files and survive deploys.
"""

from __future__ import annotations

import logging
import mimetypes
import os
import tempfile
from pathlib import Path
from typing import Any

from config import settings

logger = logging.getLogger(__name__)

_cached_client: Any = None


def gcs_uploads_enabled() -> bool:
    return settings.storage_backend == "gcs" and bool(settings.gcs_uploads_bucket)


def _storage_client():
    global _cached_client
    if _cached_client is None:
        from google.cloud import storage

        project = settings.google_cloud_project
        _cached_client = storage.Client(project=project) if project else storage.Client()
    return _cached_client


def _bucket():
    bucket_name = settings.gcs_uploads_bucket
    if not bucket_name:
        raise ValueError("GCS_UPLOADS_BUCKET is not set")
    return _storage_client().bucket(bucket_name)


def _normalize_key(storage_key: str) -> str:
    return storage_key.lstrip("/")


def upload_bytes(
    storage_key: str,
    data: bytes,
    *,
    content_type: str | None = None,
) -> None:
    """Upload bytes to GCS when ``STORAGE_BACKEND=gcs``."""
    if not gcs_uploads_enabled():
        return
    blob_name = _normalize_key(storage_key)
    guessed = content_type or mimetypes.guess_type(blob_name)[0] or "application/octet-stream"
    blob = _bucket().blob(blob_name)
    blob.upload_from_string(data, content_type=guessed)


def ensure_local_cached(storage_key: str, local_path: Path) -> Path:
    """Ensure ``storage_key`` exists at ``local_path`` by downloading from GCS if needed.

    Returns ``local_path`` unchanged if already present locally, if GCS is disabled,
    or if the object does not exist in GCS (so callers raise their normal 404/FileNotFoundError).
    """
    if local_path.exists() or not gcs_uploads_enabled():
        return local_path

    blob_name = _normalize_key(storage_key)
    blob = _bucket().blob(blob_name)
    try:
        if not blob.exists():
            return local_path
        local_path.parent.mkdir(parents=True, exist_ok=True)
        # Atomic write so concurrent readers never see a partially downloaded file.
        fd, tmp_name = tempfile.mkstemp(dir=str(local_path.parent), prefix=".gcs_dl_")
        os.close(fd)
        tmp_path = Path(tmp_name)
        try:
            blob.download_to_filename(str(tmp_path))
            os.replace(tmp_path, local_path)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise
    except Exception:
        from observability.side_effects import log_side_effect_failed

        log_side_effect_failed(logger, "GCS_DOWNLOAD_FAILED", storage_key=blob_name)
    return local_path


def get_object_size(storage_key: str, local_path: Path) -> int | None:
    """Return file size in bytes from local cache or GCS metadata."""
    if local_path.exists():
        return local_path.stat().st_size
    if not gcs_uploads_enabled():
        return None
    blob_name = _normalize_key(storage_key)
    try:
        blob = _bucket().get_blob(blob_name)
        return int(blob.size) if blob is not None and blob.size is not None else None
    except Exception:
        from observability.side_effects import log_side_effect_failed

        log_side_effect_failed(logger, "GCS_STAT_FAILED", storage_key=blob_name)
        return None


def delete_object(storage_key: str) -> None:
    """Best-effort delete of ``storage_key`` from GCS."""
    if not gcs_uploads_enabled():
        return
    blob_name = _normalize_key(storage_key)
    try:
        blob = _bucket().blob(blob_name)
        blob.delete()
    except Exception as exc:
        # Ignore NotFound (404); log other errors without failing DB cleanup.
        status_code = getattr(exc, "code", None)
        if status_code != 404:
            from observability.side_effects import log_side_effect_failed

            log_side_effect_failed(logger, "GCS_DELETE_FAILED", storage_key=blob_name)
