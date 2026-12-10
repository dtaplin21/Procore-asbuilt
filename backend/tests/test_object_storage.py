"""Tests for GCS shared object storage adapter (services.object_storage)."""

from __future__ import annotations

from pathlib import Path
from typing import Dict

import pytest
from pydantic import ValidationError

from config import Settings
from services import object_storage


class _FakeBlob:
    def __init__(self, store: Dict[str, bytes], name: str) -> None:
        self._store = store
        self.name = name

    @property
    def size(self) -> int | None:
        data = self._store.get(self.name)
        return len(data) if data is not None else None

    def exists(self) -> bool:
        return self.name in self._store

    def upload_from_string(self, data: bytes, content_type: str | None = None) -> None:
        self._store[self.name] = bytes(data)

    def download_to_filename(self, filename: str) -> None:
        Path(filename).write_bytes(self._store[self.name])

    def delete(self) -> None:
        self._store.pop(self.name, None)


class _FakeBucket:
    def __init__(self, store: Dict[str, bytes]) -> None:
        self._store = store

    def blob(self, name: str) -> _FakeBlob:
        return _FakeBlob(self._store, name)

    def get_blob(self, name: str) -> _FakeBlob | None:
        return _FakeBlob(self._store, name) if name in self._store else None


def test_config_requires_bucket_when_gcs() -> None:
    with pytest.raises(ValidationError, match="GCS_UPLOADS_BUCKET"):
        Settings(
            storage_backend="gcs",
            gcs_uploads_bucket=None,
            document_ai_gcs_input_bucket=None,
        )


def test_config_falls_back_to_document_ai_input_bucket() -> None:
    cfg = Settings(
        storage_backend="gcs",
        gcs_uploads_bucket=None,
        document_ai_gcs_input_bucket="qc-procore-integrator-document-ai-input",
    )
    assert cfg.gcs_uploads_bucket == "qc-procore-integrator-document-ai-input"


def test_gcs_upload_download_size_and_delete(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store: Dict[str, bytes] = {}
    fake_bucket = _FakeBucket(store)

    monkeypatch.setattr(object_storage.settings, "storage_backend", "gcs")
    monkeypatch.setattr(object_storage.settings, "gcs_uploads_bucket", "test-uploads")
    monkeypatch.setattr(object_storage, "_bucket", lambda: fake_bucket)

    key = "projects/2/drawings/abc_Master.pdf"
    payload = b"%PDF-1.4 fake master"

    # API container writes to GCS
    object_storage.upload_bytes(key, payload, content_type="application/pdf")
    assert store[key] == payload

    # Worker container (empty local disk) reads size and caches locally on demand
    worker_local = tmp_path / key
    assert not worker_local.exists()
    assert object_storage.get_object_size(key, worker_local) == len(payload)

    cached = object_storage.ensure_local_cached(key, worker_local)
    assert cached == worker_local
    assert worker_local.read_bytes() == payload

    # Hard delete removes from GCS
    object_storage.delete_object(key)
    assert key not in store


def test_local_mode_is_noop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(object_storage.settings, "storage_backend", "local")
    monkeypatch.setattr(object_storage.settings, "gcs_uploads_bucket", None)

    missing = tmp_path / "missing.pdf"
    assert not object_storage.gcs_uploads_enabled()
    assert object_storage.ensure_local_cached("projects/1/drawings/missing.pdf", missing) == missing
    assert not missing.exists()
    assert object_storage.get_object_size("projects/1/drawings/missing.pdf", missing) is None
