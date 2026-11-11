"""Regression tests for the P2/P3 findings of the 2026-11-11 audit (issues #13-#37)."""

import pytest
from fastapi.testclient import TestClient

from server import app
from backend.database import get_api_key, get_db_connection, get_db_session, set_api_key
from backend.models import User
from backend.routes.auth import create_access_token


@pytest.fixture
def admin_headers():
    return {"X-Freja-Token": get_api_key("freja_access_token")}


@pytest.fixture
def non_admin_headers():
    with get_db_session() as db:
        if not db.query(User).filter(User.id == 2).first():
            db.add(User(id=2, email="user2@freja.local", password_hash="hash", name="User Two", is_active=1))
            db.commit()
    return {"Authorization": f"Bearer {create_access_token(user_id=2, email='user2@freja.local')}"}


def _add_learned(topic="t"):
    with get_db_connection() as conn:
        cur = conn.execute(
            "INSERT INTO learned_knowledge (topic, summary, detailed_notes, sources, timestamp) VALUES (?, ?, ?, ?, ?)",
            (topic, "s", "n", '["https://example.com"]', "2026-11-11T10:00:00"),
        )
        conn.commit()
        return cur.lastrowid


# --- #13: /api/keys is admin-only ----------------------------------------------------------

def test_non_admin_cannot_read_keys(non_admin_headers):
    assert TestClient(app).get("/api/keys?unmask=true", headers=non_admin_headers).status_code == 403


def test_non_admin_cannot_write_keys(non_admin_headers):
    resp = TestClient(app).post("/api/keys", json={"freja_allowed_ips": "0.0.0.0/0"}, headers=non_admin_headers)
    assert resp.status_code == 403
    assert get_api_key("freja_allowed_ips", user_id=2) is None


# --- #17: post_keys validates the whole payload before writing ------------------------------

def test_post_keys_rejects_non_string_without_partial_write(admin_headers):
    set_api_key("freja_test_partial_a", "before")
    resp = TestClient(app).post(
        "/api/keys", json={"freja_test_partial_a": "after", "freja_test_partial_b": 42}, headers=admin_headers
    )
    assert resp.status_code == 400
    assert get_api_key("freja_test_partial_a") == "before"


# --- #28: learned knowledge and Instagram disconnect are admin-only ------------------------

def test_non_admin_cannot_delete_learned_knowledge(non_admin_headers):
    entry_id = _add_learned()
    resp = TestClient(app).delete(f"/api/learning/delete/{entry_id}", headers=non_admin_headers)
    assert resp.status_code == 403
    with get_db_connection() as conn:
        assert conn.execute("SELECT 1 FROM learned_knowledge WHERE id = ?", (entry_id,)).fetchone()


def test_non_admin_cannot_list_learned_knowledge(non_admin_headers):
    assert TestClient(app).get("/api/learning/list", headers=non_admin_headers).status_code == 403


def test_non_admin_cannot_disconnect_instagram(non_admin_headers):
    set_api_key("freja_instagram_access_token", "keep-me")
    resp = TestClient(app).delete("/api/instagram/status", headers=non_admin_headers)
    assert resp.status_code == 403
    assert get_api_key("freja_instagram_access_token") == "keep-me"
    set_api_key("freja_instagram_access_token", "")


# --- #36.1: learning list returns the real timestamp ----------------------------------------

def test_learning_list_returns_timestamp_not_sources(admin_headers):
    entry_id = _add_learned("timestamp-check")
    rows = TestClient(app).get("/api/learning/list", headers=admin_headers).json()
    row = next(r for r in rows if r["id"] == entry_id)
    assert row["timestamp"] == "2026-11-11T10:00:00"
    assert row["sources"] == ["https://example.com"]


# --- #37.1: /api/auth/me goes through the auth middleware ----------------------------------

def test_auth_me_failures_count_toward_lockout(admin_headers):
    """Bad tokens against /api/auth/me must trip the IP lockout like any other route, so /me
    is not an un-rate-limited oracle for guessing the access token."""
    from backend.middleware.auth import FAILED_ATTEMPT_THRESHOLD
    client = TestClient(app)
    for _ in range(FAILED_ATTEMPT_THRESHOLD):
        client.get("/api/auth/me", headers={"X-Freja-Token": "wrong"})
    # The IP is now locked out, so even the real token is refused.
    assert client.get("/api/auth/me", headers=admin_headers).status_code == 429
