"""Regression tests for the GitHub issues fixed in the 2026-12 sweep (#41-#108)."""
import asyncio
import threading
import time

import pytest
from fastapi import HTTPException
from starlette.requests import Request


def _request(headers=None, client=("127.0.0.1", 1234), path="/api/x"):
    raw = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    return Request({"type": "http", "method": "GET", "path": path, "headers": raw,
                    "client": client, "query_string": b""})


# --- #63 & co: generic error details ------------------------------------------------------

def test_internal_error_hides_exception_text_and_keeps_http_exceptions():
    from backend.errors import internal_error
    err = internal_error("ctx", RuntimeError("sqlite3: no such table C:\\secret\\keys.db"))
    assert err.status_code == 500
    assert "keys.db" not in err.detail
    passthrough = HTTPException(status_code=400, detail="bad field")
    assert internal_error("ctx", passthrough) is passthrough


# --- #41: X-Forwarded-For is read from the right -----------------------------------------

def test_client_ip_ignores_spoofed_xff_prefix(monkeypatch):
    from backend.middleware import auth
    monkeypatch.setenv("FREJA_TRUSTED_PROXIES", "10.0.0.2")
    req = _request({"X-Forwarded-For": "192.168.1.10, 8.8.8.8"}, client=("10.0.0.2", 1))
    assert auth._client_ip(req) == "8.8.8.8"
    req = _request({"X-Forwarded-For": "8.8.4.4, 10.0.0.2"}, client=("10.0.0.2", 1))
    assert auth._client_ip(req) == "8.8.4.4"
    # An untrusted peer's header is ignored entirely.
    req = _request({"X-Forwarded-For": "192.168.1.10"}, client=("8.8.8.8", 1))
    assert auth._client_ip(req) == "8.8.8.8"


# --- #78 / #92: failure maps are bounded ---------------------------------------------------

def test_failed_attempt_tracking_is_bounded(monkeypatch):
    from backend.middleware import auth
    monkeypatch.setattr(auth, "MAX_TRACKED_ADDRESSES", 50)
    auth.reset_auth_lockout()
    for i in range(200):
        auth._record_failure(f"203.0.113.{i % 250}-{i}", "/api/x")
    assert len(auth._failed_attempts) <= 51
    auth.reset_auth_lockout()


# --- #73 / #96 / #97: no unauthenticated admin fallback -----------------------------------

def test_get_current_user_without_credentials_is_401(monkeypatch):
    from backend.routes.auth import get_current_user
    monkeypatch.delenv("FREJA_ALLOW_LOCALHOST_BYPASS", raising=False)
    with pytest.raises(HTTPException) as exc:
        get_current_user(_request(client=("192.168.1.50", 1)), None)
    assert exc.value.status_code == 401


def test_master_token_resolves_to_persisted_owner():
    from backend.database import get_api_key
    from backend.routes.auth import get_current_user
    token = get_api_key("freja_access_token")
    if not token:
        pytest.skip("no access token configured in the test database")
    user = get_current_user(_request({"X-Freja-Token": token}, client=("192.168.1.50", 1)), None)
    assert user.id == 1 and user.is_active


# --- #77 / #108: one-time grants are user-bound and single use -----------------------------

def test_one_time_grant_is_bound_to_the_issuing_user():
    from backend.routes import tools
    tools.ONE_TIME_GRANTS.clear()
    key = tools._grant_key("run_windows_command", {"action_type": "run_cmd"})
    tools.issue_one_time_grant(key, user_id=1)
    assert tools.consume_one_time_grant(key, user_id=2) is False
    assert tools.consume_one_time_grant(key, user_id=1) is True
    assert tools.consume_one_time_grant(key, user_id=1) is False


def test_one_time_grant_cannot_be_double_spent_concurrently():
    from backend.routes import tools
    tools.ONE_TIME_GRANTS.clear()
    tools.issue_one_time_grant("x:y", user_id=1)
    results = []
    barrier = threading.Barrier(8)

    def spend():
        barrier.wait()
        results.append(tools.consume_one_time_grant("x:y", user_id=1))

    threads = [threading.Thread(target=spend) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count(True) == 1


# --- #91: dict-schema tool args are validated ------------------------------------------------

def test_dict_schema_validation_rejects_wrong_types_and_missing_fields():
    from backend.services.tool_registry._registry import validate_dict_schema_args
    params = {"type": "OBJECT", "properties": {
        "action": {"type": "STRING", "enum": ["list", "create"]},
        "days": {"type": "INTEGER"},
        "tags": {"type": "ARRAY", "items": {"type": "STRING"}},
    }, "required": ["action"]}
    cleaned, err = validate_dict_schema_args(params, {"action": "LIST", "days": "7", "alias": 1})
    assert err is None and cleaned["days"] == 7 and cleaned["alias"] == 1
    _, err = validate_dict_schema_args(params, {"action": "rm -rf"})
    assert "action" in err
    _, err = validate_dict_schema_args(params, {"days": 3})
    assert "action: field required" in err
    _, err = validate_dict_schema_args(params, {"action": "list", "tags": "a;b"})
    assert "tags" in err


def test_registry_rejects_non_object_args():
    from backend.services.tool_registry import execute_tool
    res = asyncio.run(execute_tool("get_weather", ["not", "a", "dict"]))
    assert "error" in res


# --- #65 / #66 / #60.3: project names and files stay inside projects/ ----------------------

@pytest.mark.parametrize("bad", ["../../etc/passwd", "..\\..\\x", "..", "C:\\Windows\\x", "~/x", "CON", "nul.txt"])
def test_project_names_cannot_escape(tmp_path, bad):
    from backend.services.project_service import ProjectManager, _sanitize_name
    cleaned = _sanitize_name(bad, fallback="fb")
    assert "/" not in cleaned and "\\" not in cleaned and ".." not in cleaned and ":" not in cleaned
    pm = ProjectManager(tmp_path)
    res = pm.save_project_file(filename=bad, content="x", subfolder="../../", project_name=bad)
    written = (pm.projects_dir / res["project"] / res["file"]).resolve()
    assert pm.projects_dir.resolve() in written.parents


def test_default_project_cannot_be_deleted_in_any_case(tmp_path):
    from backend.services.project_service import ProjectManager
    pm = ProjectManager(tmp_path)
    assert pm.delete_project("Default")["ok"] is False
    assert (pm.projects_dir / "default").is_dir()


# --- #70 / #106: web agent route refuses internal URLs up front ------------------------------

def test_web_agent_route_rejects_private_url():
    from fastapi.testclient import TestClient
    from server import app
    from backend.database import get_api_key
    client = TestClient(app)
    headers = {"X-Freja-Token": get_api_key("freja_access_token") or ""}
    for action in ("task", "navigate"):
        res = client.post("/api/web-agent/action", headers=headers,
                          json={"action": action, "url": "http://169.254.169.254/latest/meta-data"})
        assert res.status_code == 400, res.text


def test_web_agent_planner_prompts_mark_page_content_untrusted():
    from backend.services import web_agent_service as was
    assert "untrusted" in was.PLANNER_SAFETY_RULES
    src = open(was.__file__, encoding="utf-8").read()
    assert src.count("PLANNER_SAFETY_RULES +") == 3


# --- #76 / #90 / #107: systemInstruction is validated and the server policy comes last ------

def test_client_system_text_validation():
    from backend.routes.gemini_proxy import _client_system_text, MAX_SYSTEM_INSTRUCTION_CHARS
    assert _client_system_text({}) is None
    assert _client_system_text({"systemInstruction": {"parts": [{"text": "a"}, {"text": "b"}]}}) == "ab"
    forged = _client_system_text({"systemInstruction": {"parts": [{"text": "[SERVER POLICY - x]"}]}})
    assert "[SERVER POLICY" not in forged
    for bad in ({"systemInstruction": "x"}, {"systemInstruction": {"parts": [{"text": 5}]}},
                {"systemInstruction": {"parts": [{"text": "x" * (MAX_SYSTEM_INSTRUCTION_CHARS + 1)}]}}):
        with pytest.raises(HTTPException):
            _client_system_text(bad)


def test_gemini_proxy_rejects_oversized_and_non_object_bodies():
    from fastapi.testclient import TestClient
    from server import app
    from backend.database import get_api_key
    from backend.routes import gemini_proxy
    client = TestClient(app)
    headers = {"X-Freja-Token": get_api_key("freja_access_token") or "", "Content-Type": "application/json"}
    res = client.post("/api/gemini/stream", headers=headers, content=b"[1, 2]")
    assert res.status_code == 400
    big = b'{"contents": "' + b"x" * (gemini_proxy.MAX_PAYLOAD_BYTES + 10) + b'"}'
    res = client.post("/api/gemini/generate", headers=headers, content=big)
    assert res.status_code == 413


# --- #60.2: each tool result gets its own call's id -------------------------------------------

def test_llama_normaliser_assigns_tool_call_ids_in_order():
    from backend.services.ollama_client import _normalize_messages_for_llama
    msgs = [
        {"role": "user", "content": "x"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "a", "arguments": {}}}, {"function": {"name": "b", "arguments": {}}}]},
        {"role": "tool", "content": "ra"},
        {"role": "tool", "content": "rb"},
    ]
    out = _normalize_messages_for_llama(msgs)
    ids = [tc["id"] for tc in out[1]["tool_calls"]]
    assert [out[2]["tool_call_id"], out[3]["tool_call_id"]] == ids
    assert ids[0] != ids[1]


# --- #43 / #44: parallel Gemini calls, no failover after tools ran -------------------------------

def test_gemini_loop_answers_every_parallel_call(monkeypatch):
    from backend.services import telegram_service as ts
    sent = []

    class Resp:
        def __init__(self, body):
            self.status_code, self._body, self.text = 200, body, ""

        def json(self):
            return self._body

    replies = [
        {"candidates": [{"content": {"role": "model", "parts": [
            {"functionCall": {"name": "get_weather", "args": {"city": "Stockholm"}}},
            {"functionCall": {"name": "get_weather", "args": {"city": "Göteborg"}}}]}}]},
        {"candidates": [{"content": {"role": "model", "parts": [{"text": "Klart"}]}}]},
    ]

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None, headers=None, timeout=None):
            sent.append([dict(c) for c in json["contents"]])
            return Resp(replies[len(sent) - 1])

    async def fake_exec(name, args):
        return {"ok": True, "city": args.get("city")}

    monkeypatch.setattr(ts, "shared_client", lambda: Client())
    monkeypatch.setattr(ts, "execute_tool", fake_exec)
    monkeypatch.setattr("backend.routes.tools.is_tool_execution_authorized", lambda *a, **k: True)
    out = asyncio.run(ts.query_gemini_with_tools([{"role": "user", "parts": [{"text": "väder"}]}], "k", "sp"))
    assert out == "Klart"
    function_turn = sent[1][-1]
    # Gemini takes functionResponse parts in a "user" turn (af8c6ff); "function" is rejected.
    assert function_turn["role"] == "user"
    assert all("functionResponse" in p or "inlineData" in p for p in function_turn["parts"])
    assert len(function_turn["parts"]) == 2


def test_dispatch_does_not_fail_over_after_tools_ran(monkeypatch):
    from backend.services import llm_client
    monkeypatch.setattr(llm_client, "get_provider_preference", lambda: "auto")
    calls = []

    async def ollama():
        raise llm_client.ToolsAlreadyExecutedError("timeout after post", ["manage_google_calendar"])

    async def gemini():
        calls.append("gemini")
        return "x"

    with pytest.raises(llm_client.ToolsAlreadyExecutedError):
        asyncio.run(llm_client._dispatch("t", ollama, gemini))
    assert calls == []


# --- #58: manual Face Lock unlock needs the access token ------------------------------------------

def test_verify_unlock_requires_the_access_token():
    from fastapi.testclient import TestClient
    from server import app
    from backend.database import get_api_key
    from backend.routes import auth as auth_routes
    auth_routes._auth_failures.clear()
    token = get_api_key("freja_access_token") or ""
    client = TestClient(app)
    headers = {"X-Freja-Token": token}
    assert client.post("/api/auth/verify-unlock", headers=headers, json={"access_token": "nope"}).status_code == 401
    assert client.post("/api/auth/verify-unlock", headers=headers, json={"access_token": token}).status_code == 200
    auth_routes._auth_failures.clear()


def test_face_lock_has_no_credential_free_unlock():
    from pathlib import Path
    js = (Path(__file__).resolve().parent.parent / "client" / "js" / "face-auth.js").read_text(encoding="utf-8")
    assert "/api/auth/verify-unlock" in js
    assert "unlockHud('manual bypass')" not in js
    assert "setAttribute('inert'" in js


# --- #47 / #53: secret files are refused by their resolved path, whatever the spelling ---------

@pytest.mark.parametrize("name", [
    "keys.db.", "keys.db ", "keys.db::$DATA", "FREJA_~1.KEY.", ".freja_secret.key", ".env",
    ".git/config", "facebook_state.json", "backend/../keys.db", "cache/x.sqlite", "a/.ssh/id_rsa",
])
def test_resolve_readable_project_file_refuses_secret_spellings(name):
    from backend.services.codex_service import resolve_readable_project_file
    with pytest.raises(ValueError):
        resolve_readable_project_file(name)


def test_resolve_readable_project_file_allows_normal_files():
    from backend.services.codex_service import resolve_readable_project_file
    assert resolve_readable_project_file("server.py").endswith("server.py")
    assert resolve_readable_project_file(".agents/BOARD.md").endswith("BOARD.md")


def test_run_and_fix_refuses_secret_files():
    from backend.services.codex_service import codex_run_and_fix_impl
    res = asyncio.run(codex_run_and_fix_impl({"command": "pytest nope", "file_path": "facebook_state.json"}))
    assert "error" in res and "Security" in res["error"]


# --- #56: calendar times are parsed, not string-appended ---------------------------------

@pytest.mark.parametrize("raw,expected", [
    ("2026-06-12T14:00:00", "2026-06-12T14:00:00"),
    ("2026-06-12T14:00", "2026-06-12T14:00:00"),
    ("2026-06-12 14:00", "2026-06-12T14:00:00"),
    ("2026-06-12T14:00:00.123", "2026-06-12T14:00:00"),
    ("2026-06-12T12:00:00Z", "2026-06-12T14:00:00"),
    ("2026-06-12T14:00:00+02:00", "2026-06-12T14:00:00"),
    ("2026-06-12", "2026-06-12T00:00:00"),
])
def test_normalize_event_time(raw, expected):
    from backend.routes.google_calendar import normalize_event_time
    assert normalize_event_time(raw) == expected


def test_normalize_event_time_rejects_garbage():
    from backend.routes.google_calendar import normalize_event_time
    with pytest.raises(ValueError):
        normalize_event_time("tomorrow at two")


def test_calendar_save_sends_valid_rfc3339_to_google(monkeypatch):
    from backend.routes import google_calendar as gc
    sent = {}

    class _Res:
        status_code = 200
        text = ""
        def json(self):
            return {"id": "g1"}

    class _Client:
        async def __aenter__(self):
            return self
        async def __aexit__(self, *a):
            return False
        async def post(self, url, headers=None, json=None, timeout=None):
            sent.update(json)
            return _Res()

    async def _token(user_id=1):
        return "real-token"

    monkeypatch.setattr(gc, "get_google_access_token", _token)
    monkeypatch.setattr(gc, "shared_client", lambda: _Client())
    result = asyncio.run(gc.core_save_calendar_event(
        summary="PT", start_time="2026-06-12T14:00:00", end_time="2026-06-12T15:00:00"))
    assert sent["start"]["dateTime"] == "2026-06-12T14:00:00"
    assert sent["end"]["dateTime"] == "2026-06-12T15:00:00"
    assert result["event"]["google_event_id"] == "g1"


# --- #49.7: create never edits ------------------------------------------------------------

def test_calendar_tool_create_ignores_event_id(monkeypatch):
    from backend.services.tool_registry import calendar as cal
    seen = {}

    async def _save(**kwargs):
        seen.update(kwargs)
        return {"status": "success"}

    monkeypatch.setattr(cal, "core_save_calendar_event", _save)
    asyncio.run(cal.exec_manage_google_calendar({
        "action": "create", "event_id": 7, "summary": "x",
        "start_time": "2026-06-12T14:00:00", "end_time": "2026-06-12T15:00:00"}))
    assert seen["db_id"] is None
    out = asyncio.run(cal.exec_manage_google_calendar({
        "action": "edit", "summary": "x",
        "start_time": "2026-06-12T14:00:00", "end_time": "2026-06-12T15:00:00"}))
    assert "error" in out


# --- #49.6: Telegram chunking -------------------------------------------------------------

def test_telegram_long_and_empty_replies_are_sent(monkeypatch):
    from backend.services import telegram_service as ts
    sent = []

    async def _chunk(token, chat_id, text, fallback=None, use_html=True, retries=3):
        sent.append((text, use_html))
        return True

    monkeypatch.setattr(ts, "_send_telegram_chunk", _chunk)
    assert asyncio.run(ts.send_telegram_message("t", "1", "")) is True
    assert sent[-1][0] == ts.EMPTY_REPLY_PLACEHOLDER
    sent.clear()
    long_text = ("word " * 2000).strip()
    asyncio.run(ts.send_telegram_message("t", "1", f"<b>{long_text}</b>", _plain_text_fallback=long_text))
    assert len(sent) >= 3
    assert all(len(text) <= 4096 and use_html is False for text, use_html in sent)
    assert " ".join(t for t, _ in sent).split() == long_text.split()


# --- #49.8: learned knowledge is bounded --------------------------------------------------

def test_get_learned_knowledge_is_limited():
    from backend.database import get_db_connection
    from backend.services.tool_registry import learning as lt
    with get_db_connection() as conn:
        cur = conn.cursor()
        for i in range(lt.MAX_LISTING_RESULTS + 5):
            cur.execute("INSERT INTO learned_knowledge (topic, summary, detailed_notes, sources) VALUES (?, ?, ?, ?)",
                        (f"limit-topic-{i}", "s", "long notes", "[]"))
        conn.commit()
    try:
        out = asyncio.run(lt.exec_get_learned_knowledge({}))
        assert len(out["learned_knowledge"]) == lt.MAX_LISTING_RESULTS
        assert all(e["detailed_notes"] is None for e in out["learned_knowledge"])
        out = asyncio.run(lt.exec_get_learned_knowledge({"query": "limit-topic"}))
        assert len(out["learned_knowledge"]) == lt.MAX_QUERY_RESULTS
    finally:
        with get_db_connection() as conn:
            conn.execute("DELETE FROM learned_knowledge WHERE topic LIKE 'limit-topic-%'")
            conn.commit()


# --- #57: migrate_db ----------------------------------------------------------------------

def test_migrate_db_refuses_same_database(tmp_path):
    from scripts.migrate_db import _same_database, migrate_database
    db = tmp_path / "x.db"
    url = f"sqlite:///{db}"
    assert _same_database(url, url)
    assert not _same_database(url, f"sqlite:///{tmp_path / 'y.db'}")
    with pytest.raises(SystemExit):
        migrate_database(url, url)


# --- #60.4: web agent tasks are serialized ------------------------------------------------

def test_web_agent_tasks_do_not_overlap(monkeypatch):
    from backend.services.web_agent_service import WebAgentService
    agent = WebAgentService()
    active = {"n": 0, "max": 0}

    async def _locked(prompt, start_url, max_steps):
        active["n"] += 1
        active["max"] = max(active["max"], active["n"])
        await asyncio.sleep(0.01)
        active["n"] -= 1
        return {"ok": True}

    monkeypatch.setattr(agent, "_run_autonomous_task_locked", _locked)

    async def _both():
        await asyncio.gather(agent.run_autonomous_task("a"), agent.run_autonomous_task("b"))

    asyncio.run(_both())
    assert active["max"] == 1


# --- #80: client proxy path validation ----------------------------------------------------

@pytest.mark.parametrize("path", [
    "/api/../secret", "/api/..%2f..%2fetc", "/api/%2e%2e/x", "/api/a\\b", "/api/x%0d%0aHost:evil",
    "/static/x",
])
def test_client_proxy_rejects_unsafe_paths(path):
    import run_client
    assert run_client.build_backend_url(path) is None


def test_client_proxy_accepts_normal_paths():
    import run_client
    url = run_client.build_backend_url("/api/keys?unmask=true")
    assert url == f"{run_client.BACKEND_TARGET.rstrip('/')}/api/keys?unmask=true"


# --- no shipped third-party API keys -----------------------------------------------------

def test_roburformaai_has_no_hardcoded_key(monkeypatch):
    from backend.services import roburformaai_service as rs
    monkeypatch.delenv("FREJA_ROBURFORMAAI_API_KEY", raising=False)
    assert not hasattr(rs, "DEFAULT_API_KEY")
    assert rs.RoburformaAIService()._default_key == ""


# --- Instagram support removed -------------------------------------------------------------

def test_instagram_support_is_removed():
    from fastapi.testclient import TestClient
    from server import app
    from backend.database import set_api_key, get_api_key, _purge_removed_instagram_keys
    from backend.services import tool_registry as tr
    assert not any("instagram" in d["name"] for d in tr.TOOL_DECLARATIONS)
    assert not any("/api/instagram" in getattr(r, "path", "") for r in app.routes)
    set_api_key("freja_instagram_access_token", "stale")
    _purge_removed_instagram_keys()
    assert not get_api_key("freja_instagram_access_token")
