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


# --- #25 / #37: SSRF guard for the learning scraper, verdict TTL, renderer sandbox -----------

def test_host_verdict_cache_expires(monkeypatch):
    import asyncio
    from backend.services import web_agent_service as was
    calls = []

    def fake_getaddrinfo(host, port):
        calls.append(host)
        return [(None, None, None, None, ("93.184.216.34", 0))]

    monkeypatch.setattr(was.socket, "getaddrinfo", fake_getaddrinfo)
    was._host_verdicts.clear()
    assert asyncio.run(was._host_is_public("rebind.example"))
    assert asyncio.run(was._host_is_public("rebind.example"))
    assert len(calls) == 1  # cached
    host, (expires, verdict) = next(iter(was._host_verdicts.items()))
    was._host_verdicts[host] = (0.0, verdict)  # force expiry
    asyncio.run(was._host_is_public("rebind.example"))
    assert len(calls) == 2  # re-resolved after the TTL
    was._host_verdicts.clear()


def test_chromium_args_keep_sandbox_unless_root(monkeypatch):
    import os
    from backend.services.web_agent_service import chromium_launch_args
    if os.name == "nt":
        assert "--no-sandbox" not in chromium_launch_args()
    else:
        monkeypatch.setattr(os, "geteuid", lambda: 1000)
        assert "--no-sandbox" not in chromium_launch_args()


def _local_http_server():
    import http.server
    import threading
    hits = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"<html><body>internal secret</body></html>")

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, hits


def _chromium_available():
    import asyncio
    from playwright.async_api import async_playwright

    async def probe():
        async with async_playwright() as p:
            b = await p.chromium.launch(headless=True)
            await b.close()
    try:
        asyncio.run(probe())
        return True
    except Exception:
        return False


@pytest.mark.skipif(not _chromium_available(), reason="Playwright Chromium is not installed")
def test_learn_topic_never_fetches_private_hosts(monkeypatch):
    import asyncio
    from backend.services import learning_service

    server, hits = _local_http_server()
    url = f"http://127.0.0.1:{server.server_port}/internal"

    async def fake_search(topic):
        return [{"title": "Internal", "link": url}]

    monkeypatch.setattr(learning_service, "perform_search", fake_search)
    try:
        with pytest.raises(Exception, match="Could not read"):
            asyncio.run(learning_service._learn_topic("ssrf test", learning_service.LearningRun()))
    finally:
        server.shutdown()
    assert hits == []


@pytest.mark.skipif(not _chromium_available(), reason="Playwright Chromium is not installed")
def test_guard_route_blocks_private_navigation():
    import asyncio
    from playwright.async_api import async_playwright
    from backend.services.web_agent_service import guard_route

    server, hits = _local_http_server()

    async def run():
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context()
            await context.route("**/*", guard_route)
            page = await context.new_page()
            with pytest.raises(Exception):
                await page.goto(f"http://127.0.0.1:{server.server_port}/", timeout=5000)
            await browser.close()
    try:
        asyncio.run(run())
    finally:
        server.shutdown()
    assert hits == []


# --- #36.5: project context and web-agent artifacts are bounded -----------------------------

def test_project_context_is_capped(tmp_path):
    from backend.services.project_service import ProjectManager
    pm = ProjectManager(workspace_root=tmp_path)
    pm.create_project("big")
    folder = pm.get_project_path("big") / "browser"
    folder.mkdir(parents=True, exist_ok=True)
    for i in range(200):
        (folder / f"web_agent_{i}.md").write_text("x" * 5000, encoding="utf-8")
    ctx = pm.get_project_context("big", max_files=10, max_total_chars=20_000)
    assert len(ctx) < 22_000
    assert "older files not shown" in ctx


def test_prune_artifacts_keeps_newest(tmp_path):
    import os
    from backend.services.project_service import ProjectManager
    pm = ProjectManager(workspace_root=tmp_path)
    for i in range(10):
        f = tmp_path / f"browser_{i}.jpg"
        f.write_bytes(b"x")
        os.utime(f, (i, i))
    assert pm.prune_artifacts(tmp_path, "browser_*.jpg", keep=3) == 7
    assert sorted(p.name for p in tmp_path.glob("browser_*.jpg")) == ["browser_7.jpg", "browser_8.jpg", "browser_9.jpg"]


# --- #26: the Gemini key never reaches the URL, errors, or the HUD -------------------------

def test_gemini_url_has_no_key():
    from backend.services.gemini_client import build_generate_url
    assert "key=" not in build_generate_url("gemini-2.5-flash", "AIzaSECRET")


def test_scrub_secrets_removes_key_shapes():
    from backend.services.gemini_client import scrub_secrets
    set_api_key("freja_gemini_apikey", "AIzaSyD-THIS_IS_A_TEST_KEY_1234567890abc")
    try:
        text = ("POST https://x/models/m:generateContent?key=AIzaSyD-THIS_IS_A_TEST_KEY_1234567890abc "
                "failed; also AIzaSyD-THIS_IS_A_TEST_KEY_1234567890abc")
        cleaned = scrub_secrets(text)
        assert "THIS_IS_A_TEST_KEY" not in cleaned
        assert "key=***" in cleaned
    finally:
        set_api_key("freja_gemini_apikey", "")


def test_proxy_error_detail_does_not_leak_key(admin_headers, monkeypatch):
    from backend.services import llm_client
    secret = "AIzaSyD-LEAK_CHECK_KEY_1234567890abcdefg"
    set_api_key("freja_gemini_apikey", secret)

    async def boom(*a, **kw):
        raise Exception(f"500 Server Error for url https://g/models/m:generateContent?key={secret}")

    monkeypatch.setattr(llm_client, "_dispatch", boom)
    try:
        resp = TestClient(app).post("/api/gemini/generate", json={"contents": [{"role": "user", "parts": [{"text": "hi"}]}]},
                                    headers=admin_headers)
        assert resp.status_code == 500
        assert secret not in resp.text
    finally:
        set_api_key("freja_gemini_apikey", "")


# --- #29: Google Calendar is scoped to the caller -------------------------------------------

def test_calendar_save_uses_callers_google_account(non_admin_headers, monkeypatch):
    from backend.routes import google_calendar as gc
    seen = []

    async def fake_token(user_id=1):
        seen.append(user_id)
        return None

    monkeypatch.setattr(gc, "get_google_access_token", fake_token)
    resp = TestClient(app).post("/api/google_calendar/data", headers=non_admin_headers, json={
        "summary": "User 2 event", "start_time": "2026-11-12T10:00", "end_time": "2026-11-12T11:00"})
    assert resp.status_code == 200, resp.text
    assert seen == [2]
    with get_db_connection() as conn:
        conn.execute("DELETE FROM google_calendar_events WHERE id = ?", (resp.json()["event"]["id"],))
        conn.commit()


def test_calendar_sync_only_touches_the_syncing_users_rows(monkeypatch):
    import asyncio
    import datetime
    from backend.routes import google_calendar as gc

    start = (datetime.date.today() + datetime.timedelta(days=2)).isoformat() + "T10:00:00"
    with get_db_connection() as conn:
        conn.execute("DELETE FROM google_calendar_events WHERE google_event_id IN ('u2-evt', 'u1-gone')")
        conn.execute("INSERT INTO google_calendar_events (user_id, google_event_id, summary, start_time, end_time) "
                     "VALUES (2, 'u2-evt', 'user 2', ?, ?)", (start, start))
        conn.execute("INSERT INTO google_calendar_events (user_id, google_event_id, summary, start_time, end_time) "
                     "VALUES (1, 'u1-gone', 'admin deleted on google', ?, ?)", (start, start))
        conn.commit()

    async def fake_token(user_id=1):
        return "REAL_TOKEN"

    class FakeResp:
        status_code = 200

        def json(self):
            return {"items": []}

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, *a, **k):
            return FakeResp()

    async def no_sleep(*a, **k):
        return None

    monkeypatch.setattr(gc, "get_google_access_token", fake_token)
    monkeypatch.setattr(gc, "shared_client", lambda: FakeClient())
    monkeypatch.setattr(gc.asyncio, "sleep", no_sleep)
    asyncio.run(gc.run_google_calendar_sync_task(user_id=1))

    with get_db_connection() as conn:
        ids = {r[0] for r in conn.execute(
            "SELECT google_event_id FROM google_calendar_events WHERE google_event_id IN ('u2-evt', 'u1-gone')")}
        conn.execute("DELETE FROM google_calendar_events WHERE google_event_id = 'u2-evt'")
        conn.commit()
    assert ids == {"u2-evt"}  # the admin's stale event is gone, user 2's event survives


# --- #30: converse history is per user; clear removes legacy NULL rows ----------------------

def test_converse_history_is_scoped_per_user():
    from backend.services import converse_service as cs
    with get_db_connection() as conn:
        conn.execute("DELETE FROM chat_history WHERE content LIKE 'scope-test-%'")
        conn.execute("INSERT INTO chat_history (user_id, sender, content, timestamp, channel) "
                     "VALUES (2, 'user', 'scope-test-user2', '2026-11-11T10:00:00', 'android')")
        conn.commit()
    cs._persist("user", "scope-test-admin", "android", 1)
    admin_texts = [c["parts"][0]["text"] for c in cs._load_recent_contents(limit=50, user_id=1)]
    user2_texts = [c["parts"][0]["text"] for c in cs._load_recent_contents(limit=50, user_id=2)]
    assert "scope-test-admin" in admin_texts and "scope-test-user2" not in admin_texts
    assert user2_texts == ["scope-test-user2"]
    with get_db_connection() as conn:
        assert conn.execute("SELECT user_id FROM chat_history WHERE content = 'scope-test-admin'").fetchone()[0] == 1
        conn.execute("DELETE FROM chat_history WHERE content LIKE 'scope-test-%'")
        conn.commit()


def test_admin_clear_removes_legacy_null_rows(admin_headers):
    with get_db_connection() as conn:
        conn.execute("INSERT INTO chat_history (user_id, sender, content, timestamp, channel) "
                     "VALUES (NULL, 'user', 'legacy-null-row', '2026-01-01T00:00:00', 'android')")
        conn.commit()
    assert TestClient(app).post("/api/chat/clear", headers=admin_headers).status_code == 200
    with get_db_connection() as conn:
        assert conn.execute("SELECT 1 FROM chat_history WHERE content = 'legacy-null-row'").fetchone() is None


# --- #31: keys and chat history go through the engine (Postgres mode) -----------------------

def test_postgres_url_pins_installed_driver():
    from backend.database import _with_pg_driver
    assert _with_pg_driver("postgresql://u@h/db") == "postgresql+psycopg2://u@h/db"
    assert _with_pg_driver("postgres://u@h/db") == "postgresql+psycopg2://u@h/db"
    assert _with_pg_driver("sqlite:///x.db") == "sqlite:///x.db"


def test_api_keys_and_chat_use_the_engine_not_the_sqlite_file(tmp_path, monkeypatch):
    """Simulates Postgres mode: the engine points at a different database than DB_FILE.
    Keys and converse turns must land in (and be read from) the engine's database."""
    import sqlite3
    from sqlalchemy import create_engine
    from backend import database
    from backend.models import Base
    from backend.services import converse_service as cs

    other = create_engine(f"sqlite:///{tmp_path / 'engine.db'}")
    Base.metadata.create_all(bind=other)
    monkeypatch.setattr(database, "engine", other)
    database.clear_api_key_cache()

    database.set_api_key("freja_engine_probe", "via-engine")
    assert database.get_api_key("freja_engine_probe") == "via-engine"
    cs._persist("user", "engine-probe-turn", "android", 1)
    assert [c["parts"][0]["text"] for c in cs._load_recent_contents(user_id=1)] == ["engine-probe-turn"]

    file_conn = sqlite3.connect(database.DB_FILE)
    assert file_conn.execute("SELECT 1 FROM api_keys WHERE key_name = 'freja_engine_probe'").fetchone() is None
    assert file_conn.execute("SELECT 1 FROM chat_history WHERE content = 'engine-probe-turn'").fetchone() is None
    file_conn.close()
    database.clear_api_key_cache()


# --- #32 / #33: client wiring ---------------------------------------------------------------

def _client_js(name):
    from backend.config import PROJECT_ROOT
    return (PROJECT_ROOT / "client" / name).read_text(encoding="utf-8")


def test_hud_does_not_force_a_gemini_model():
    for name in ("gemini.js", "memory.js"):
        assert "generate?model=" not in _client_js(name), name


def test_mem0_server_key_survives_reload_and_empty_save():
    memory = _client_js("memory.js")
    assert "this.serverConfigured" in memory and "setServerConfigured" in memory
    assert "setServerConfigured" in _client_js("app.js")
    events = _client_js("js/ui-events.js")
    save_block = events[events.index("btn-save-memory-api"):]
    save_block = save_block[:save_block.index("NEURAL MEMORY CONFIGURATION SECURED")]
    assert "if (mem0Key)" in save_block


# --- #34: capture_screen hands the model the image -------------------------------------------

def test_capture_screen_returns_attachable_image(monkeypatch):
    import asyncio
    from backend.routes import optics
    from backend.services.tool_registry import split_attached_image
    from backend.services.tool_registry.workspace_web_tools import exec_capture_screen

    monkeypatch.setattr(optics, "capture_desktop_jpeg_b64",
                        lambda: {"ok": True, "width": 10, "height": 5, "image_b64": "QUJD"})
    result = asyncio.run(exec_capture_screen({}))
    clean, image = split_attached_image(result)
    assert image == {"mimeType": "image/jpeg", "data": "QUJD"}
    assert "attach_image" not in clean and "QUJD" not in str(clean)


def test_gemini_tool_loop_sends_image_part(monkeypatch):
    import asyncio
    from backend.routes import tools as tools_route
    from backend.services import telegram_service as ts

    sent = []

    class FakeResp:
        status_code = 200

        def __init__(self, body):
            self._body = body

        def json(self):
            return self._body

    replies = [
        {"candidates": [{"content": {"role": "model", "parts": [{"functionCall": {"name": "capture_screen", "args": {}}}]}}]},
        {"candidates": [{"content": {"role": "model", "parts": [{"text": "Jag ser en skärm."}]}}]},
    ]

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None, headers=None, timeout=None):
            import copy
            sent.append(copy.deepcopy(json))
            return FakeResp(replies[len(sent) - 1])

    async def fake_execute(name, args):
        return {"ok": True, "attach_image": {"mimeType": "image/jpeg", "data": "SU1H"}}

    monkeypatch.setattr(ts, "shared_client", lambda: FakeClient())
    monkeypatch.setattr(ts, "execute_tool", fake_execute)
    monkeypatch.setattr(tools_route, "is_tool_execution_authorized", lambda *a, **k: True)
    reply = asyncio.run(ts.query_gemini_with_tools([{"role": "user", "parts": [{"text": "vad är på skärmen?"}]}], "key", "sys"))
    assert reply == "Jag ser en skärm."
    function_turn = sent[1]["contents"][-1]
    assert function_turn["role"] == "function"
    assert {"inlineData": {"mimeType": "image/jpeg", "data": "SU1H"}} in function_turn["parts"]
    assert "SU1H" not in str(function_turn["parts"][0])


def test_ollama_tool_loop_sends_image_as_user_message(monkeypatch):
    import asyncio
    from backend.routes import tools as tools_route
    from backend.services import ollama_client
    from backend.services import telegram_service as ts

    seen = []
    replies = [
        {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "capture_screen", "arguments": {}}}]},
        {"role": "assistant", "content": "Klart."},
    ]

    async def fake_chat(messages, tools):
        import copy
        seen.append(copy.deepcopy(messages))
        return replies[len(seen) - 1]

    async def fake_execute(name, args):
        return {"ok": True, "attach_image": {"mimeType": "image/jpeg", "data": "SU1H"}}

    monkeypatch.setattr(ollama_client, "chat_with_tools", fake_chat)
    monkeypatch.setattr(ts, "execute_tool", fake_execute)
    monkeypatch.setattr(tools_route, "is_tool_execution_authorized", lambda *a, **k: True)
    assert asyncio.run(ts._telegram_tool_loop_ollama([{"role": "user", "parts": [{"text": "skärm?"}]}], "sys")) == "Klart."
    last = seen[1][-1]
    assert last["role"] == "user"
    assert last["content"][1]["image_url"]["url"] == "data:image/jpeg;base64,SU1H"


# --- #14: login hardening -------------------------------------------------------------------

def test_login_with_empty_password_hash_is_401_not_500():
    with get_db_session() as db:
        if not db.query(User).filter(User.email == "nohash@example.com").first():
            db.add(User(email="nohash@example.com", password_hash="", name="No hash", is_active=1))
            db.commit()
    resp = TestClient(app).post("/api/auth/login", json={"email": "nohash@example.com", "password": "whatever1"})
    assert resp.status_code == 401


def test_login_unknown_email_still_runs_bcrypt(monkeypatch):
    from backend.routes import auth
    calls = []
    real = auth.bcrypt.checkpw
    monkeypatch.setattr(auth.bcrypt, "checkpw", lambda pw, h: calls.append(1) or real(pw, h))
    resp = TestClient(app).post("/api/auth/login", json={"email": "nobody@example.com", "password": "whatever1"})
    assert resp.status_code == 401
    assert calls, "no bcrypt work for an unknown email leaks account existence via timing"


def test_auth_failure_map_is_pruned():
    import time
    from backend.routes import auth
    auth._auth_failures.clear()
    auth._auth_failures["login:198.51.100.1"] = [time.time() - 10_000]
    auth._check_auth_rate_limit("login:203.0.113.9")
    assert "login:198.51.100.1" not in auth._auth_failures
    assert "login:203.0.113.9" not in auth._auth_failures  # no empty entries created


def test_memory_prompt_keeps_chrono_directive():
    js = _client_js("gemini.js")
    # The memory block is appended to the prompt that already carries the chrono directive,
    # never rebuilt from this.systemPrompt alone.
    assert "let dynamicSystemPrompt = basePrompt + chronoDirective;" in js
    assert "dynamicSystemPrompt += `\\n\\n[LONG-TERM MEMORY" in js
    assert "toISOString().split('T')[0]" not in js


# --- #37.4: Instagram IDs and limit are validated -------------------------------------------

@pytest.mark.parametrize("bad_id", ["123/../me/accounts", "123?fields=access_token", "abc", "1 2"])
def test_instagram_rejects_non_numeric_ids(bad_id):
    import asyncio
    from backend.services import instagram_service as ig
    assert "numeric" in asyncio.run(ig.get_comments(bad_id))["error"]
    assert "numeric" in asyncio.run(ig.post_comment_reply(bad_id, "hej"))["error"]


def test_instagram_media_limit_is_clamped(monkeypatch):
    import asyncio
    from backend.services import instagram_service as ig
    seen = {}

    async def fake_graph(client, method, path, token, params=None, data=None, timeout=None):
        seen["limit"] = params["limit"]
        return {"data": []}, None

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

    monkeypatch.setattr(ig, "_require_config", lambda need_account=True: ("tok", "1789", None))
    monkeypatch.setattr(ig, "_graph_request", fake_graph)
    monkeypatch.setattr(ig, "shared_client", lambda: FakeClient())
    asyncio.run(ig.get_recent_media(limit=100000))
    assert seen["limit"] == ig.MAX_MEDIA_LIMIT


# --- #37.5: client-side storage -------------------------------------------------------------

def test_google_secrets_never_written_to_localstorage():
    for name in ("js/ui-init.js", "js/ui-events.js"):
        js = _client_js(name)
        for secret in ("freja_google_calendar_client_secret", "freja_google_calendar_refresh_token"):
            assert f'localStorage.setItem("{secret}"' not in js and f"localStorage.setItem('{secret}'" not in js, (name, secret)
    assert "setKey('input-google-calendar-client-secret', 'freja_google_calendar_client_secret', false)" in _client_js("js/ui-init.js")


def test_domain_credentials_rendered_as_text():
    js = _client_js("js/ui-dashboards.js")
    assert "${cred.domain}" not in js and "${cred.username}" not in js
    assert ".cred-domain').textContent" in js


# --- #21 follow-up: "Allow always" for run_windows_command is per action for run_cmd --------

def test_tool_level_allow_does_not_cover_run_cmd():
    from backend.routes import tools as tools_route
    set_api_key("freja_tool_run_windows_command_allowed", "true")
    set_api_key("freja_tool_run_windows_command_run_cmd_allowed", "false")
    try:
        assert tools_route.is_tool_execution_authorized("run_windows_command", {"action_type": "open_url", "target": "https://x"})
        assert not tools_route.is_tool_execution_authorized("run_windows_command", {"action_type": "run_cmd", "target": "whoami"})
        set_api_key("freja_tool_run_windows_command_run_cmd_allowed", "true")
        assert tools_route.is_tool_execution_authorized("run_windows_command", {"action_type": "run_cmd", "target": "whoami"})
    finally:
        set_api_key("freja_tool_run_windows_command_allowed", "false")
        set_api_key("freja_tool_run_windows_command_run_cmd_allowed", "false")


def test_hud_uses_separate_run_cmd_permission_key():
    js = _client_js("js/ui-tools.js")
    assert "freja_tool_run_windows_command_run_cmd_allowed" in js
