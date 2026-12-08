"""Tests for backend/routes/auth.py (user registration, login, JWT validation)."""

import pytest
from fastapi.testclient import TestClient
from server import app
from backend.database import get_db_session, init_db
from backend.models import User

client = TestClient(app)


@pytest.fixture(autouse=True)
def allow_registration(monkeypatch):
    monkeypatch.setenv("FREJA_ALLOW_REGISTRATION", "true")


def test_register_disabled_by_default(monkeypatch):
    monkeypatch.delenv("FREJA_ALLOW_REGISTRATION", raising=False)
    resp = client.post("/api/auth/register", json={"email": "nobody_x@example.com", "password": "password123"})
    assert resp.status_code == 403


@pytest.fixture(autouse=True)
def setup_db():
    init_db()
    with get_db_session() as db:
        # Clean up test users
        db.query(User).filter(User.email.in_(["testuser@example.com", "loginuser@example.com"])).delete(synchronize_session=False)
        db.commit()


def test_register_and_login_flow():
    # 1. Register a new user
    reg_resp = client.post(
        "/api/auth/register",
        json={"email": "testuser@example.com", "password": "securepassword123", "name": "Test User"}
    )
    assert reg_resp.status_code == 200
    data = reg_resp.json()
    assert "access_token" in data
    assert data["email"] == "testuser@example.com"
    token = data["access_token"]

    # 2. Get /api/auth/me with Bearer token
    me_resp = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert me_resp.status_code == 200
    me_data = me_resp.json()
    assert me_data["email"] == "testuser@example.com"
    assert me_data["name"] == "Test User"

    # 3. Login with registered credentials
    login_resp = client.post(
        "/api/auth/login",
        json={"email": "testuser@example.com", "password": "securepassword123"}
    )
    assert login_resp.status_code == 200
    login_data = login_resp.json()
    assert "access_token" in login_data

    # 4. Login with invalid password fails
    fail_resp = client.post(
        "/api/auth/login",
        json={"email": "testuser@example.com", "password": "wrongpassword"}
    )
    assert fail_resp.status_code == 401


def test_user_chat_isolation():
    res_a = client.post("/api/auth/register", json={"email": "usera_iso@example.com", "password": "passa123"}).json()
    if "access_token" not in res_a:
        res_a = client.post("/api/auth/login", json={"email": "usera_iso@example.com", "password": "passa123"}).json()

    res_b = client.post("/api/auth/register", json={"email": "userb_iso@example.com", "password": "passb123"}).json()
    if "access_token" not in res_b:
        res_b = client.post("/api/auth/login", json={"email": "userb_iso@example.com", "password": "passb123"}).json()

    token_a = res_a["access_token"]
    token_b = res_b["access_token"]

    # User A posts a message
    client.post(
        "/api/chat/message",
        json={"sender": "user", "content": "Hemligt meddelande från User A", "channel": "web"},
        headers={"Authorization": f"Bearer {token_a}"}
    )

    # User B posts a message
    client.post(
        "/api/chat/message",
        json={"sender": "user", "content": "Hemligt meddelande från User B", "channel": "web"},
        headers={"Authorization": f"Bearer {token_b}"}
    )

    # User A fetches history
    hist_a = client.get("/api/chat/history", headers={"Authorization": f"Bearer {token_a}"}).json()
    contents_a = [m["content"] for m in hist_a]
    assert "Hemligt meddelande från User A" in contents_a
    assert "Hemligt meddelande från User B" not in contents_a

    # User B fetches history
    hist_b = client.get("/api/chat/history", headers={"Authorization": f"Bearer {token_b}"}).json()
    contents_b = [m["content"] for m in hist_b]
    assert "Hemligt meddelande från User B" in contents_b
    assert "Hemligt meddelande från User A" not in contents_b


def test_forwarded_request_does_not_get_localhost_bypass(monkeypatch):
    """A reverse proxy on the same host makes remote callers look like loopback (issue #4)."""
    monkeypatch.setenv("FREJA_ALLOW_LOCALHOST_BYPASS", "true")
    local = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000))
    assert local.get("/api/keys").status_code == 200
    assert local.get("/api/keys", headers={"X-Forwarded-For": "203.0.113.9"}).status_code == 401


def test_non_admin_jwt_cannot_use_tool_endpoints(monkeypatch):
    """A valid but non-admin JWT must not reach admin-only routes (issue #3)."""
    monkeypatch.setenv("FREJA_ALLOW_REGISTRATION", "true")
    reg = client.post("/api/auth/register", json={"email": "nonadmin_tools@example.com", "password": "password123"})
    token = reg.json()["access_token"]
    try:
        h = {"Authorization": f"Bearer {token}"}
        assert client.post("/api/tools/execute", json={"name": "x"}, headers=h).status_code == 403
        assert client.get("/api/system/db-status", headers=h).status_code == 403
        assert client.post("/api/gemini/generate", json={"contents": []}, headers=h).status_code == 403
        assert client.post("/api/elevenlabs/tts/voice123", json={"text": "hej"}, headers=h).status_code == 403
        assert client.post("/api/mem0/search", json={"query": "hej"}, headers=h).status_code == 403
    finally:
        with get_db_session() as db:
            db.query(User).filter(User.email == "nonadmin_tools@example.com").delete(synchronize_session=False)
            db.commit()


def test_jwt_of_deleted_user_is_rejected(monkeypatch):
    monkeypatch.setenv("FREJA_ALLOW_REGISTRATION", "true")
    token = client.post("/api/auth/register", json={"email": "ghost_user@example.com", "password": "password123"}).json()["access_token"]
    with get_db_session() as db:
        db.query(User).filter(User.email == "ghost_user@example.com").delete(synchronize_session=False)
        db.commit()
    assert client.get("/api/keys", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_loopback_bypass_rejects_cross_site_and_rebinding(monkeypatch):
    """A web page open in the user's browser must not ride the loopback bypass (CSRF / DNS rebinding)."""
    from backend.middleware.auth import reset_auth_lockout
    monkeypatch.setenv("FREJA_ALLOW_LOCALHOST_BYPASS", "true")
    local = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000))
    assert local.get("/api/keys", headers={"Origin": "http://localhost"}).status_code == 200
    # Cross-site simple POST from a public origin
    assert local.post("/api/keys", content="{}", headers={"Origin": "https://evil.example", "Content-Type": "text/plain"}).status_code == 403
    assert local.get("/api/keys", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    # DNS rebinding: attacker hostname resolves to 127.0.0.1
    assert local.get("/api/keys", headers={"Host": "evil.example:8888"}).status_code == 403
    # Repeated hostile requests must not lock the real user out
    for _ in range(15):
        local.get("/api/keys", headers={"Origin": "https://evil.example"})
    assert local.get("/api/keys").status_code == 200
    reset_auth_lockout()
