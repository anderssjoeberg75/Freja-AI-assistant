"""Regression tests for the 2026-11-11 security audit (P1 fixes).

1. backend/config.py must only read the global settings freja_database_url and
   freja_jwt_secret from the administrator's row (user_id = 1); a non-admin user could
   otherwise point the whole app at a database they control or pick the JWT secret.
2. POST /api/keys must refuse those keys from non-admins (and the JWT secret from anyone).
3. POST /api/chat/converse runs the full tool loop, so it is admin-only like /api/tools/execute.
"""

import sqlite3

import pytest
from fastapi.testclient import TestClient

from server import app
from backend import config
from backend.database import get_api_key, get_db_session
from backend.models import User
from backend.routes.auth import create_access_token
from backend.services import converse_service


@pytest.fixture
def admin_headers():
    return {"X-Freja-Token": get_api_key("freja_access_token") or "test_admin_token"}


@pytest.fixture
def non_admin_headers():
    with get_db_session() as db:
        if not db.query(User).filter(User.id == 2).first():
            db.add(User(id=2, email="user2@freja.local", password_hash="hash", name="User Two", is_active=1))
            db.commit()
    return {"Authorization": f"Bearer {create_access_token(user_id=2, email='user2@freja.local')}"}


def _make_keys_db(path, rows):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE api_keys (id INTEGER PRIMARY KEY, user_id INTEGER, key_name TEXT, key_value TEXT)")
    conn.executemany("INSERT INTO api_keys (user_id, key_name, key_value) VALUES (?, ?, ?)", rows)
    conn.commit()
    conn.close()


def test_config_ignores_non_admin_database_url(tmp_path, monkeypatch):
    db_file = tmp_path / "keys.db"
    _make_keys_db(db_file, [(2, "freja_database_url", "postgresql://attacker.example/db")])
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(config, "DB_FILE", str(db_file))
    assert config._get_database_url() == f"sqlite:///{db_file}"


def test_config_ignores_non_admin_jwt_secret(tmp_path, monkeypatch):
    db_file = tmp_path / "keys.db"
    _make_keys_db(db_file, [(2, "freja_jwt_secret", "attacker")])
    monkeypatch.delenv("JWT_SECRET", raising=False)
    monkeypatch.setattr(config, "DB_FILE", str(db_file))
    secret = config._get_jwt_secret()
    assert secret != "attacker"
    # A fresh admin secret was generated and persisted for user 1.
    conn = sqlite3.connect(db_file)
    owners = [r[0] for r in conn.execute("SELECT user_id FROM api_keys WHERE key_name='freja_jwt_secret'")]
    conn.close()
    assert sorted(owners) == [1, 2]


@pytest.mark.parametrize("key", ["freja_database_url", "freja_jwt_secret"])
def test_non_admin_cannot_write_global_config_keys(key, non_admin_headers):
    # Since #13, /api/keys is admin-only, so a non-admin is refused before any key is looked at.
    resp = TestClient(app).post("/api/keys", json={key: "attacker"}, headers=non_admin_headers)
    assert resp.status_code == 403
    assert get_api_key(key, user_id=2) is None


def test_jwt_secret_is_never_writable_via_api(admin_headers):
    resp = TestClient(app).post("/api/keys", json={"freja_jwt_secret": "x"}, headers=admin_headers)
    assert resp.status_code == 400


def test_converse_rejects_non_admin(non_admin_headers, monkeypatch):
    async def must_not_run(*args, **kwargs):
        raise AssertionError("converse must not run for a non-admin user")

    monkeypatch.setattr(converse_service, "generate_freja_reply", must_not_run)
    resp = TestClient(app).post("/api/chat/converse", json={"text": "ta en skärmdump"}, headers=non_admin_headers)
    assert resp.status_code == 403


def test_converse_allows_admin(admin_headers, monkeypatch):
    async def fake_reply(text, *, channel="android", image_base64=None, user_id=1):
        return "ok"

    monkeypatch.setattr(converse_service, "generate_freja_reply", fake_reply)
    resp = TestClient(app).post("/api/chat/converse", json={"text": "Hej"}, headers=admin_headers)
    assert resp.status_code == 200
    assert resp.json() == {"reply": "ok"}


# --- run_windows_command run_cmd: git is limited to read-only subcommands -------------------

from backend.services.tool_registry import execute_tool  # noqa: E402


@pytest.mark.anyio
@pytest.mark.parametrize("target", [
    'git config core.fsmonitor "calc.exe"',
    'git config alias.x "!calc.exe"',
    "git push origin main",
    "git push origin :main",
    "git branch evil",
    "git checkout main",
    "git",
])
async def test_run_cmd_git_rejects_non_readonly_subcommands(target):
    result = await execute_tool("run_windows_command", {"action_type": "run_cmd", "target": target})
    assert "Security error" in result.get("error", "")


@pytest.mark.anyio
@pytest.mark.parametrize("target", ["git status", "git log", "git diff", "git show HEAD", "git branch"])
async def test_run_cmd_git_allows_readonly_subcommands(target):
    import os
    if os.name == "nt":
        pytest.skip("would actually run git on Windows")
    result = await execute_tool("run_windows_command", {"action_type": "run_cmd", "target": target})
    # Validation passed; only the non-Windows guard stops it here.
    assert "Security error" not in result.get("error", "")
    assert "only available on Windows" in result.get("error", "")
