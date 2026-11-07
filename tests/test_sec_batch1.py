import sys
import pytest
import logging
from fastapi.testclient import TestClient
from server import app
from backend.database import get_api_key, get_db_session
from backend.models import User, ChatHistory, GoogleCalendarEvent
from backend.routes.auth import create_access_token
from backend.routes.settings import MemoryLogHandler, add_system_log, SYSTEM_LOGS


@pytest.fixture
def admin_token():
    return get_api_key("freja_access_token") or "test_admin_token"


@pytest.fixture
def non_admin_headers():
    # Create or retrieve user 2
    with get_db_session() as db:
        user2 = db.query(User).filter(User.id == 2).first()
        if not user2:
            user2 = User(id=2, email="user2@freja.local", password_hash="hash", name="User Two", is_active=1)
            db.add(user2)
            db.commit()
    token = create_access_token(user_id=2, email="user2@freja.local")
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def admin_headers(admin_token):
    return {"X-Freja-Token": admin_token}


def test_grant_once_requires_admin(admin_headers, non_admin_headers):
    client = TestClient(app)
    # Non-admin user gets 403
    resp_non_admin = client.post(
        "/api/tools/grant_once",
        headers=non_admin_headers,
        json={"name": "run_windows_command", "args": {"action_type": "open_url", "target": "https://example.com"}},
    )
    assert resp_non_admin.status_code == 403

    # Admin gets 200
    resp_admin = client.post(
        "/api/tools/grant_once",
        headers=admin_headers,
        json={"name": "run_windows_command", "args": {"action_type": "open_url", "target": "https://example.com"}},
    )
    assert resp_admin.status_code == 200


def test_setup_postgres_and_system_logs_require_admin(admin_headers, non_admin_headers):
    client = TestClient(app)
    # Decommissioned endpoint returns 404
    resp = client.post("/api/system/setup-postgres", headers=non_admin_headers)
    assert resp.status_code == 404

    # Non-admin gets 403 on get system logs
    resp_logs = client.get("/api/system/logs", headers=non_admin_headers)
    assert resp_logs.status_code == 403

    # Admin gets 200 on logs
    resp_admin_logs = client.get("/api/system/logs", headers=admin_headers)
    assert resp_admin_logs.status_code == 200


def test_memory_log_handler_redacts_sensitive_params():
    handler = MemoryLogHandler()
    record = logging.LogRecord(
        name="test_logger",
        level=logging.INFO,
        pathname="test.py",
        lineno=1,
        msg="GET /api/test?token=supersecret123&password=mypassword456 HTTP/1.1",
        args=(),
        exc_info=None
    )
    handler.emit(record)
    assert len(SYSTEM_LOGS) > 0
    latest_msg = SYSTEM_LOGS[-1]["message"]
    assert "token=[REDACTED]" in latest_msg
    assert "password=[REDACTED]" in latest_msg
    assert "supersecret123" not in latest_msg
    assert "mypassword456" not in latest_msg


def test_telegram_endpoints_require_admin(admin_headers, non_admin_headers):
    client = TestClient(app)
    # Non-admin gets 403 on status and config
    resp_status = client.get("/api/telegram/status", headers=non_admin_headers)
    assert resp_status.status_code == 403

    resp_config = client.post("/api/telegram/config", headers=non_admin_headers, json={"token": "t", "chat_id": "c"})
    assert resp_config.status_code == 403

    # Admin gets 200 on status
    resp_admin_status = client.get("/api/telegram/status", headers=admin_headers)
    assert resp_admin_status.status_code == 200


def test_google_calendar_multi_tenant_isolation(admin_headers, non_admin_headers):
    client = TestClient(app)
    # Admin creates an event
    create_resp = client.post(
        "/api/google_calendar/data",
        headers=admin_headers,
        json={
            "summary": "Admin Secret Meeting",
            "start_time": "2026-10-20 10:00",
            "end_time": "2026-10-20 11:00",
            "location": "Secret HQ"
        }
    )
    assert create_resp.status_code == 200
    event_id = create_resp.json()["event"]["id"]

    # Non-admin user gets calendar data - must NOT see admin's event
    user2_resp = client.get("/api/google_calendar/data?days=30", headers=non_admin_headers)
    assert user2_resp.status_code == 200
    user2_event_ids = [e["id"] for e in user2_resp.json()]
    assert event_id not in user2_event_ids

    # Non-admin user cannot delete admin's event
    del_resp = client.delete(f"/api/google_calendar/delete?id={event_id}", headers=non_admin_headers)
    assert del_resp.status_code in (403, 404)

    # Admin can delete the event
    admin_del = client.delete(f"/api/google_calendar/delete?id={event_id}", headers=admin_headers)
    assert admin_del.status_code == 200


def test_chat_history_isolation_from_telegram(admin_headers, non_admin_headers):
    client = TestClient(app)
    # Insert a telegram message for user 1
    with get_db_session() as db:
        msg = ChatHistory(user_id=1, sender="user", content="Secret telegram text", timestamp="2026-10-20T10:00:00", channel="telegram")
        db.add(msg)
        db.commit()

    # Admin sees it
    admin_hist = client.get("/api/chat/history", headers=admin_headers)
    assert admin_hist.status_code == 200
    admin_contents = [m["content"] for m in admin_hist.json()]
    assert "Secret telegram text" in admin_contents

    # Non-admin user does NOT see it
    user2_hist = client.get("/api/chat/history", headers=non_admin_headers)
    assert user2_hist.status_code == 200
    user2_contents = [m["content"] for m in user2_hist.json()]
    assert "Secret telegram text" not in user2_contents


def test_token_qr_requires_admin(admin_headers, non_admin_headers):
    client = TestClient(app)
    # Non-admin gets 403 on token-qr
    resp = client.get("/api/system/token-qr", headers=non_admin_headers)
    assert resp.status_code == 403

    # Admin gets 200 (or png image)
    resp_admin = client.get("/api/system/token-qr", headers=admin_headers)
    assert resp_admin.status_code == 200


def test_system_update_requires_admin(non_admin_headers):
    client = TestClient(app)
    resp = client.post("/api/system/update", headers=non_admin_headers)
    assert resp.status_code == 403


def test_learning_credentials_require_admin(non_admin_headers):
    client = TestClient(app)
    resp = client.get("/api/learning/credentials", headers=non_admin_headers)
    assert resp.status_code == 403
    resp_post = client.post("/api/learning/credentials", json={"domain": "example.com", "username": "u", "password": "p"}, headers=non_admin_headers)
    assert resp_post.status_code == 403
    resp_del = client.delete("/api/learning/credentials/example_com", headers=non_admin_headers)
    assert resp_del.status_code == 403


def test_ollama_models_ssrf_and_admin(non_admin_headers, admin_headers):
    client = TestClient(app)
    # Non-admin cannot provide custom base_url
    resp = client.get("/api/system/ollama-models?base_url=http://127.0.0.1:11434", headers=non_admin_headers)
    assert resp.status_code == 403

    # Cloud metadata address blocked even for admin
    resp_meta = client.get("/api/system/ollama-models?base_url=http://169.254.169.254", headers=admin_headers)
    assert resp_meta.status_code == 400


@pytest.mark.skipif(sys.platform != "win32", reason="Windows-only behaviour")
def test_open_app_blocks_dangerous_binaries_and_scripts():
    import pytest
    from backend.services.tool_registry.system import exec_run_windows_command
    import asyncio

    # Test .msi extension blocked
    res = asyncio.run(exec_run_windows_command({"action_type": "open_app", "target": "malware.msi"}))
    assert "error" in res
    assert "not allowed via open_app" in res["error"]

    # Test python executable blocked
    res2 = asyncio.run(exec_run_windows_command({"action_type": "open_app", "target": "python.exe"}))
    assert "error" in res2
    assert "not allowed via open_app" in res2["error"]


def test_jwt_fallback_secret_not_hardcoded(monkeypatch):
    from backend.config import _get_jwt_secret
    # Force DB error
    monkeypatch.setattr("sqlite3.connect", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("DB locked")))
    monkeypatch.delenv("JWT_SECRET", raising=False)
    secret = _get_jwt_secret()
    assert secret != "freja_jwt_secret_key_change_in_production"
    assert len(secret) >= 32

