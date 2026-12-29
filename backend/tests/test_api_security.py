"""Session gate, company membership, token sealing, and failed retries."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from config import settings
from errors import Conflict
from main import app
from models.models import Company, Project, User, UserCompany
from services.idempotency import reject_failed_replay
from services.token_cipher import reveal_token, seal_token


def test_open_gate_lets_anyone_list_projects() -> None:
    previous_auth = settings.auth_required
    settings.auth_required = False
    try:
        client = TestClient(app)
        response = client.get("/api/projects")
        assert response.status_code == 200
        assert "items" in response.json()
    finally:
        settings.auth_required = previous_auth


def test_closed_gate_requires_a_session() -> None:
    previous_auth = settings.auth_required
    previous_env = settings.app_env
    settings.auth_required = True
    settings.app_env = "production"
    try:
        client = TestClient(app)
        response = client.get("/api/projects")
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "UNAUTHENTICATED"
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok", "service": "qc-qa-platform"}
    finally:
        settings.auth_required = previous_auth
        settings.app_env = previous_env


def test_member_cannot_open_another_companys_project(
    db_session: Session, project: Project
) -> None:
    from api.security import COOKIE_NAME, dump_session

    other = Company(name="Other Co", procore_company_id=f"pc-{uuid.uuid4().hex[:8]}")
    from services.passwords import hash_password

    outsider = User(
        email=f"outsider-{uuid.uuid4().hex[:8]}@example.com",
        password_hash=hash_password("correct-horse"),
        session_version=1,
    )
    db_session.add_all([other, outsider])
    db_session.flush()
    db_session.add(
        UserCompany(user_id=int(outsider.id), company_id=int(other.id), role="member")
    )
    db_session.commit()

    previous_auth = settings.auth_required
    previous_env = settings.app_env
    settings.auth_required = True
    settings.app_env = "production"
    try:
        client = TestClient(app)
        client.cookies.set(COOKIE_NAME, dump_session({"uid": int(outsider.id)}))
        response = client.get(f"/api/projects/{project.id}")
        assert response.status_code == 403
        own = client.get("/api/projects")
        assert own.status_code == 200
        assert all(item["id"] != project.id for item in own.json()["items"])
    finally:
        settings.auth_required = previous_auth
        settings.app_env = previous_env


def test_oauth_state_expires_and_rejects_tampering() -> None:
    from api.security import make_oauth_state, oauth_state_is_valid

    state = make_oauth_state(7)
    assert oauth_state_is_valid(state) is True
    assert oauth_state_is_valid(state + "x") is False
    assert oauth_state_is_valid("1.nonce.sig") is False


def test_session_cookie_round_trip() -> None:
    from api.security import dump_session, load_session

    token = dump_session({"uid": 7, "procore_user_id": "42", "sv": 1})
    loaded = load_session(token)
    assert loaded is not None
    assert loaded["uid"] == 7
    assert loaded["procore_user_id"] == "42"
    assert loaded["sv"] == 1
    assert load_session(token + "x") is None


def test_token_seal_round_trip() -> None:
    sealed = seal_token("secret-token")
    assert sealed.startswith("enc:")
    assert reveal_token(sealed) == "secret-token"
    assert reveal_token("legacy-plain") == "legacy-plain"


def test_token_decrypt_fails_closed_on_tampered_ciphertext() -> None:
    sealed = seal_token("secret-token")
    tampered = sealed[:-2] + ("A" if sealed[-2] != "A" else "B") + sealed[-1]
    try:
        reveal_token(tampered)
        raise AssertionError("tampered token should not decrypt")
    except ValueError as exc:
        assert "decrypt" in str(exc).lower()


def test_absolute_storage_key_outside_the_upload_root_is_rejected() -> None:
    from services.file_storage import resolve_stored_file_path

    assert resolve_stored_file_path("/etc/passwd") is None


def test_session_cookie_is_kept_on_http_and_marked_secure_on_https() -> None:
    from api.security import clear_session_cookie_header, session_cookie_header

    http_cookie = session_cookie_header({"uid": 1, "procore_user_id": "9"}, secure=False)
    assert "Secure" not in http_cookie
    assert "SameSite=Lax" in http_cookie
    assert "Max-Age=" in http_cookie

    https_cookie = session_cookie_header({"uid": 1, "procore_user_id": "9"}, secure=True)
    assert "SameSite=None" in https_cookie
    assert "Secure" in https_cookie

    assert "Max-Age=0" in clear_session_cookie_header(secure=False)


def test_session_remembers_the_signed_in_procore_user(
    db_session: Session, company: Company
) -> None:
    from datetime import datetime, timedelta, timezone

    from api.security import COOKIE_NAME, dump_session
    from models.models import ProcoreConnection

    procore_user_id = uuid.uuid4().hex[:12]
    from services.passwords import hash_password

    user = User(
        email=f"persist-{uuid.uuid4().hex[:8]}@example.com",
        password_hash=hash_password("correct-horse"),
        session_version=1,
    )
    db_session.add(user)
    db_session.flush()
    db_session.add(
        ProcoreConnection(
            company_id=int(company.id),
            access_token="access",
            refresh_token="refresh",
            token_expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
            procore_user_id=procore_user_id,
            is_active=True,
        )
    )
    db_session.commit()

    previous_auth = settings.auth_required
    previous_env = settings.app_env
    settings.auth_required = True
    settings.app_env = "production"
    try:
        client = TestClient(app)
        client.cookies.set(
            COOKIE_NAME,
            dump_session({"uid": int(user.id), "procore_user_id": procore_user_id}),
        )
        remembered = client.get("/api/procore/session")
        assert remembered.status_code == 200
        body = remembered.json()
        assert body["connected"] is True
        assert body["procore_user_id"] == procore_user_id
        assert body["active_company_id"] == int(company.id)

        anonymous = TestClient(app)
        signed_out = anonymous.get("/api/procore/session")
        assert signed_out.status_code == 401
        probe = anonymous.get("/api/auth/session")
        assert probe.status_code == 200
        assert probe.json()["authenticated"] is False
    finally:
        settings.auth_required = previous_auth
        settings.app_env = previous_env


def test_failed_idempotency_replay_is_rejected() -> None:
    with pytest.raises(Conflict):
        reject_failed_replay("failed")
    reject_failed_replay("completed")
