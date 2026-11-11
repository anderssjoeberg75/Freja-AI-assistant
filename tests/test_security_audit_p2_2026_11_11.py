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


# --- #22: no hard-coded OmniRoute key -------------------------------------------------------

def test_omniroute_fails_closed_without_key(monkeypatch):
    import asyncio
    from backend.services import codex_service
    monkeypatch.setattr(codex_service, "DEFAULT_OMNIROUTE_API_KEY", "")
    set_api_key("freja_omniroute_api_key", "")
    res = asyncio.run(codex_service._call_omniroute_coding("hello"))
    assert res["ok"] is False
    assert "API key" in res["error"]


# --- #23: codex sandbox bypasses ------------------------------------------------------------

@pytest.mark.parametrize("code", [
    "import timeit\ntimeit.timeit(\"import os; os.system('id')\")",
    "import posix\nposix.system('id')",
    "import nt\nnt.system('id')",
    "import pydoc\npydoc.pipepager('x', 'id')",
    "from . import secrets_module",
])
def test_python_sandbox_blocks_non_allowlisted_modules(code):
    from backend.services.codex_service import verify_safe_python_code
    with pytest.raises(ValueError, match="Security error"):
        verify_safe_python_code(code)


def test_python_sandbox_allows_plain_computation():
    from backend.services.codex_service import verify_safe_python_code
    verify_safe_python_code("import math, json\nfrom collections import Counter\nprint(math.sqrt(2), json.dumps(Counter('aab')))")


@pytest.mark.parametrize("cmd", ["pythonw -c \"print(1)\"", "pyw -c 1", "wsl ls"])
def test_shell_sandbox_blocks_other_interpreters(cmd):
    from backend.services.codex_service import verify_safe_shell_command
    with pytest.raises(ValueError, match="Security error"):
        verify_safe_shell_command(cmd)


def test_shell_refused_without_docker_unless_local_opt_in(monkeypatch):
    import asyncio
    from backend.services import codex_service
    monkeypatch.setenv("FREJA_CODEX_SANDBOX", "auto")
    monkeypatch.setattr(codex_service, "_docker_available", lambda: False)
    res = asyncio.run(codex_service.execute_codex_code_impl({"language": "shell", "code": "ls"}))
    assert res["exit_code"] == -1
    assert "Docker sandbox" in res["output"]


@pytest.mark.parametrize("command", [
    "pytest -p evil_plugin tests",
    "pytest -o addopts=-pevil tests",
    "pytest --rootdir=/tmp tests",
    "python -c \"import os\"",
    "bash run.sh",
    "pytest ../../etc",
])
def test_run_and_fix_rejects_unsafe_commands(command):
    from backend.services.codex_service import parse_run_and_fix_command
    with pytest.raises(ValueError, match="Security error"):
        parse_run_and_fix_command(command)


def test_run_and_fix_builds_argv_with_own_interpreter():
    import sys
    from backend.services.codex_service import parse_run_and_fix_command
    assert parse_run_and_fix_command("pytest -q -x tests/test_search.py -k 'foo and bar'") == [
        sys.executable, "-m", "pytest", "-q", "-x", "tests/test_search.py", "-k", "foo and bar"]
    assert parse_run_and_fix_command("python -m pytest tests") == [sys.executable, "-m", "pytest", "tests"]
    assert parse_run_and_fix_command("python backend/cache/x.py") == [sys.executable, "backend/cache/x.py"]


def test_run_and_fix_clamps_max_retries(monkeypatch):
    import asyncio
    from backend.services import codex_service
    calls = []

    async def fake_exec(argv, *a, **kw):
        calls.append(argv)
        return {"exit_code": 1, "stdout": "", "stderr": "", "output": "fail"}

    async def fake_llm(*a, **kw):
        return ""

    monkeypatch.setattr(codex_service, "run_subprocess_exec", fake_exec)
    monkeypatch.setattr(codex_service.llm_client, "generate_text", fake_llm)
    res = asyncio.run(codex_service.codex_run_and_fix_impl(
        {"command": "pytest tests", "file_path": "tests/conftest.py", "max_retries": 1000}))
    import os
    if res.get("backup_file") and os.path.exists(res["backup_file"]):
        os.remove(res["backup_file"])
    assert len(calls) == codex_service.RUN_AND_FIX_MAX_RETRIES + 1


# --- #24: UNC paths and protocol handlers in run_windows_command ----------------------------

@pytest.mark.parametrize("action,target", [
    ("open_folder", "\\\\attacker.tld\\share"),
    ("open_folder", "\\\\attacker@SSL\\x"),
    ("open_folder", "//attacker.tld/share"),
    ("open_app", "//host/share/app.exe"),
    ("open_app", "\\\\?\\UNC\\host\\share\\app.exe"),
])
def test_run_windows_command_rejects_network_paths(action, target):
    import asyncio
    from backend.services.tool_registry.system import exec_run_windows_command
    res = asyncio.run(exec_run_windows_command({"action_type": action, "target": target}))
    assert "UNC" in res["error"]


@pytest.mark.parametrize("action,target", [
    ("open_app", "search-ms:query=x&crumb=location:\\\\attacker\\s"),
    ("open_app", "ms-msdt:/id PCWDiagnostic"),
    ("open_app", "ms-settings:privacy"),
    ("open_app", "ms-officecmd:{}"),
    ("open_folder", "file:C:/Windows"),
])
def test_run_windows_command_rejects_protocol_handlers(action, target):
    import asyncio
    from backend.services.tool_registry.system import exec_run_windows_command
    res = asyncio.run(exec_run_windows_command({"action_type": action, "target": target}))
    assert "Protocol handlers are not allowed" in res["error"]


def test_run_windows_command_drive_paths_pass_validation():
    import asyncio, os
    from backend.services.tool_registry.system import exec_run_windows_command
    res = asyncio.run(exec_run_windows_command({"action_type": "open_folder", "target": "C:\\Users"}))
    if os.name != "nt":
        assert res["error"] == "This tool is currently only available on Windows systems."


def test_run_cmd_echo_no_longer_allowlisted():
    import asyncio
    from backend.services.tool_registry.system import exec_run_windows_command
    res = asyncio.run(exec_run_windows_command({"action_type": "run_cmd", "target": "echo hi"}))
    assert "not in the list of approved commands" in res["error"]
