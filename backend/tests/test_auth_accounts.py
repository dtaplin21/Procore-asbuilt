"""First-party signup, sign-in, sessions, roles, and Procore attachment."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from config import cors_allowed_origins, settings
from main import app
from models.models import Company, Drawing, EvidenceRecord, Project, User, UserCompany
from services.accounts import find_user_by_email
from services.login_throttle import reset_for_tests
from services.passwords import hash_password

ORIGIN = {"Origin": cors_allowed_origins()[0]}
PASSWORD = "correct-horse"


@pytest.fixture(autouse=True)
def _reset_throttle():
    reset_for_tests()
    yield
    reset_for_tests()


def _email() -> str:
    return f"user-{uuid.uuid4().hex[:10]}@example.com"


def _client() -> TestClient:
    return TestClient(app)


def _signup(client: TestClient, email: str, password: str = PASSWORD):
    return client.post(
        "/api/auth/signup",
        json={"email": email, "password": password},
        headers=ORIGIN,
    )


def _signin(client: TestClient, email: str, password: str = PASSWORD):
    return client.post(
        "/api/auth/signin",
        json={"email": email, "password": password},
        headers=ORIGIN,
    )


def test_signup_persists_account_company_and_cookie(db_session: Session) -> None:
    email = _email()
    client = _client()
    response = _signup(client, email.upper())
    assert response.status_code == 200
    body = response.json()
    assert body["authenticated"] is True
    assert body["user"]["email"] == email
    assert body["companies"][0]["role"] == "admin"
    assert body["session_token"]
    assert "qc_session" in response.cookies

    user = find_user_by_email(db_session, email)
    assert user is not None
    assert user.password_hash
    assert user.email == email
    membership = (
        db_session.query(UserCompany)
        .filter(UserCompany.user_id == user.id)
        .one()
    )
    company = db_session.get(Company, membership.company_id)
    assert company is not None
    assert company.procore_company_id != "local"
    assert membership.role == "admin"


def test_signup_rejects_duplicate_email() -> None:
    email = _email()
    first = _signup(_client(), email)
    assert first.status_code == 200
    second = _signup(_client(), email)
    assert second.status_code == 409


def test_signin_and_wrong_password_and_null_hash(db_session: Session) -> None:
    email = _email()
    assert _signup(_client(), email).status_code == 200

    ok = _signin(_client(), email)
    assert ok.status_code == 200
    assert ok.json()["user"]["email"] == email

    wrong = _signin(_client(), email, "wrong-password")
    unknown = _signin(_client(), f"missing-{uuid.uuid4().hex[:8]}@example.com")
    assert wrong.status_code == 401
    assert unknown.status_code == 401
    assert wrong.json()["error"]["message"] == unknown.json()["error"]["message"]

    legacy = User(email=f"legacy-{uuid.uuid4().hex[:8]}@example.com", password_hash=None)
    db_session.add(legacy)
    db_session.commit()
    null_hash = _signin(_client(), legacy.email)
    assert null_hash.status_code == 401
    assert null_hash.json()["error"]["message"] == wrong.json()["error"]["message"]


def test_closed_gate_session_probe_and_signout() -> None:
    previous_auth = settings.auth_required
    previous_env = settings.app_env
    settings.auth_required = True
    settings.app_env = "production"
    try:
        anonymous = _client()
        blocked = anonymous.get("/api/projects")
        assert blocked.status_code == 401
        probe = anonymous.get("/api/auth/session")
        assert probe.status_code == 200
        assert probe.json()["auth_required"] is True
        assert probe.json()["authenticated"] is False

        email = _email()
        signed = _client()
        assert _signup(signed, email).status_code == 200
        session = signed.get("/api/auth/session")
        assert session.status_code == 200
        assert session.json()["authenticated"] is True
        assert session.json()["user"]["email"] == email

        out = signed.post("/api/auth/signout", headers=ORIGIN)
        assert out.status_code == 200
        after = signed.get("/api/projects")
        assert after.status_code == 401
    finally:
        settings.auth_required = previous_auth
        settings.app_env = previous_env


def test_bearer_session_token_works_without_cookie() -> None:
    previous_auth = settings.auth_required
    previous_env = settings.app_env
    settings.auth_required = True
    settings.app_env = "production"
    try:
        email = _email()
        signed = _client()
        created = _signup(signed, email)
        assert created.status_code == 200
        token = created.json()["session_token"]
        assert token

        bearer = _client()
        probe = bearer.get(
            "/api/auth/session",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert probe.status_code == 200
        assert probe.json()["authenticated"] is True
        assert probe.json()["user"]["email"] == email

        listed = bearer.get(
            "/api/projects",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert listed.status_code == 200
    finally:
        settings.auth_required = previous_auth
        settings.app_env = previous_env


def test_two_clients_keep_independent_sessions() -> None:
    previous_auth = settings.auth_required
    previous_env = settings.app_env
    settings.auth_required = True
    settings.app_env = "production"
    try:
        first = _client()
        second = _client()
        email_a = _email()
        email_b = _email()
        assert _signup(first, email_a).status_code == 200
        assert _signup(second, email_b).status_code == 200
        assert first.get("/api/auth/session").json()["user"]["email"] == email_a
        assert second.get("/api/auth/session").json()["user"]["email"] == email_b
        first.post("/api/auth/signout", headers=ORIGIN)
        assert first.get("/api/auth/session").json()["authenticated"] is False
        assert second.get("/api/auth/session").json()["authenticated"] is True
    finally:
        settings.auth_required = previous_auth
        settings.app_env = previous_env


def _member_and_admin(db_session: Session) -> tuple[User, User, Project, Drawing, EvidenceRecord]:
    company = Company(name="Role Co", procore_company_id=f"pc-{uuid.uuid4().hex[:8]}")
    db_session.add(company)
    db_session.flush()
    admin = User(
        email=_email(),
        password_hash=hash_password(PASSWORD),
        session_version=1,
    )
    member = User(
        email=_email(),
        password_hash=hash_password(PASSWORD),
        session_version=1,
    )
    db_session.add_all([admin, member])
    db_session.flush()
    db_session.add_all(
        [
            UserCompany(user_id=int(admin.id), company_id=int(company.id), role="admin"),
            UserCompany(user_id=int(member.id), company_id=int(company.id), role="member"),
        ]
    )
    project = Project(
        company_id=int(company.id),
        name="Role Project",
        procore_project_id=f"pp-{uuid.uuid4().hex[:8]}",
    )
    db_session.add(project)
    db_session.flush()
    drawing = Drawing(
        project_id=int(project.id),
        source="upload",
        name="role.pdf",
        processing_status="pending",
    )
    evidence = EvidenceRecord(
        project_id=int(project.id),
        type="spec",
        title="Role evidence",
        status="new",
    )
    db_session.add_all([drawing, evidence])
    db_session.commit()
    db_session.refresh(admin)
    db_session.refresh(member)
    db_session.refresh(project)
    db_session.refresh(drawing)
    db_session.refresh(evidence)
    return admin, member, project, drawing, evidence


def test_member_cannot_delete_admin_can(db_session: Session) -> None:
    admin, member, project, drawing, evidence = _member_and_admin(db_session)
    previous_auth = settings.auth_required
    previous_env = settings.app_env
    settings.auth_required = True
    settings.app_env = "production"
    try:
        member_client = _client()
        assert _signin(member_client, member.email).status_code == 200
        denied_drawing = member_client.delete(
            f"/api/projects/{project.id}/drawings/{drawing.id}",
            headers=ORIGIN,
        )
        denied_evidence = member_client.delete(
            f"/api/projects/{project.id}/evidence-records/{evidence.id}",
            headers=ORIGIN,
        )
        assert denied_drawing.status_code == 403
        assert denied_evidence.status_code == 403

        admin_client = _client()
        assert _signin(admin_client, admin.email).status_code == 200
        deleted = admin_client.delete(
            f"/api/projects/{project.id}/drawings/{drawing.id}",
            headers=ORIGIN,
        )
        assert deleted.status_code == 204
    finally:
        settings.auth_required = previous_auth
        settings.app_env = previous_env


def test_outsider_cannot_open_another_company(db_session: Session, project: Project) -> None:
    previous_auth = settings.auth_required
    previous_env = settings.app_env
    settings.auth_required = True
    settings.app_env = "production"
    try:
        outsider = _client()
        assert _signup(outsider, _email()).status_code == 200
        response = outsider.get(f"/api/projects/{project.id}")
        assert response.status_code == 403
        missing = outsider.get("/api/objects/not-a-real-object")
        assert missing.status_code == 404
    finally:
        settings.auth_required = previous_auth
        settings.app_env = previous_env


def test_procore_callback_requires_application_session() -> None:
    previous_auth = settings.auth_required
    previous_env = settings.app_env
    settings.auth_required = True
    settings.app_env = "production"
    try:
        client = _client()
        response = client.get("/api/procore/oauth/callback?code=abc&state=1.nonce.1.sig")
        assert response.status_code == 401
        authorize = client.get("/api/procore/oauth/authorize", follow_redirects=False)
        assert authorize.status_code == 401
    finally:
        settings.auth_required = previous_auth
        settings.app_env = previous_env


def test_procore_disconnect_keeps_application_session(db_session: Session) -> None:
    from models.models import ProcoreConnection

    previous_auth = settings.auth_required
    previous_env = settings.app_env
    settings.auth_required = True
    settings.app_env = "production"
    try:
        client = _client()
        email = _email()
        assert _signup(client, email).status_code == 200
        user = find_user_by_email(db_session, email)
        assert user is not None
        membership = (
            db_session.query(UserCompany).filter(UserCompany.user_id == user.id).one()
        )
        procore_user_id = uuid.uuid4().hex[:12]
        db_session.add(
            ProcoreConnection(
                company_id=int(membership.company_id),
                access_token="access",
                refresh_token="refresh",
                token_expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
                procore_user_id=procore_user_id,
                is_active=True,
            )
        )
        db_session.commit()

        from api.security import COOKIE_NAME, dump_session

        client.cookies.set(
            COOKIE_NAME,
            dump_session(
                {
                    "uid": int(user.id),
                    "sv": int(user.session_version or 1),
                    "procore_user_id": procore_user_id,
                }
            ),
        )
        disconnected = client.post(
            f"/api/procore/disconnect?user_id={procore_user_id}",
            headers={**ORIGIN, "Idempotency-Key": uuid.uuid4().hex},
        )
        assert disconnected.status_code == 200
        session = client.get("/api/auth/session")
        assert session.status_code == 200
        assert session.json()["authenticated"] is True
        assert session.json()["user"]["email"] == email
    finally:
        settings.auth_required = previous_auth
        settings.app_env = previous_env


def test_mismatched_session_version_is_rejected(db_session: Session) -> None:
    from api.security import COOKIE_NAME, dump_session

    email = _email()
    client = _client()
    assert _signup(client, email).status_code == 200
    user = find_user_by_email(db_session, email)
    assert user is not None
    user.session_version = int(user.session_version or 1) + 1
    db_session.add(user)
    db_session.commit()

    previous_auth = settings.auth_required
    previous_env = settings.app_env
    settings.auth_required = True
    settings.app_env = "production"
    try:
        stale = _client()
        stale.cookies.set(
            COOKIE_NAME,
            dump_session({"uid": int(user.id), "sv": 1}),
        )
        response = stale.get("/api/projects")
        assert response.status_code == 401
    finally:
        settings.auth_required = previous_auth
        settings.app_env = previous_env
