"""Regression tests for the December 2026 issue sweep (GitHub issues #118-#151)."""

import asyncio
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

import backend.routes.tools as tools_mod
from backend.database import get_api_key, set_api_key

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture
def client():
    from server import app
    return TestClient(app)


@pytest.fixture
def admin_headers():
    return {"X-Freja-Token": get_api_key("freja_access_token") or ""}


# --- #120 / #138: one action field, conflicting fields refused --------------------------------
def test_conflicting_action_fields_are_refused():
    set_api_key("freja_tool_manage_files_allowed", "true")
    try:
        assert tools_mod.is_tool_execution_authorized("manage_files", {"action": "read", "path": "a.txt"})
        assert not tools_mod.is_tool_execution_authorized("manage_files", {"action": "write", "path": "a.txt"})
        # The executor reads `action`; a decoy `action_type=read` must not pass the read permission.
        assert not tools_mod.is_tool_execution_authorized(
            "manage_files", {"action": "write", "action_type": "read", "path": "a.txt", "content": "x"})
    finally:
        set_api_key("freja_tool_manage_files_allowed", "false")


def test_grant_for_open_url_cannot_run_a_different_action():
    tools_mod.ONE_TIME_GRANTS.clear()
    approved = {"action_type": "open_url", "target": "https://example.com"}
    tools_mod.issue_one_time_grant(tools_mod._grant_key("run_windows_command", approved), tools_mod.OWNER_USER_ID)
    assert not tools_mod.is_tool_execution_authorized(
        "run_windows_command", {"action": "open_url", "action_type": "run_cmd", "target": "whoami"})
    tools_mod.ONE_TIME_GRANTS.clear()


# --- #119: open_app needs a confirmation per call; trailing dots and more extensions refused --
def test_open_app_is_never_covered_by_allow_always():
    set_api_key("freja_tool_run_windows_command_allowed", "true")
    try:
        assert tools_mod.is_tool_execution_authorized("run_windows_command", {"action_type": "open_url", "target": "https://x"})
        assert not tools_mod.is_tool_execution_authorized(
            "run_windows_command", {"action_type": "open_app", "target": "C:\\Users\\a\\Downloads\\payload.exe"})
    finally:
        set_api_key("freja_tool_run_windows_command_allowed", "false")


@pytest.mark.parametrize("target", [
    "C:\\x\\evil.bat.", "C:\\x\\evil.bat ", "C:\\x\\help.chm", "C:\\x\\a.msc", "C:\\x\\link.url",
    "C:\\x\\app.appref-ms", "C:\\x\\a.settingcontent-ms", "C:\\x\\file.txt::$DATA",
])
def test_open_app_rejects_denylist_bypasses(target):
    from backend.services.tool_registry.system import exec_run_windows_command
    res = _run(exec_run_windows_command({"action_type": "open_app", "target": target}))
    assert "Security error" in res.get("error", ""), res


# --- #118 / #140: run_and_fix only runs tests/ and scripts/, never @argfiles -----------------
@pytest.mark.parametrize("command", [
    "pytest -q @projects/default/notes/args.txt",
    "pytest -k @args.txt tests",
    "pytest projects/default/notes",
    "pytest backend/cache",
    "python projects/default/evil.py",
    "python backend/cache/git_workspace/x.py",
    "pytest tests/does_not_exist_xyz.py",
])
def test_run_and_fix_refuses_planted_paths(command):
    from backend.services.codex_service import parse_run_and_fix_command
    with pytest.raises(ValueError):
        parse_run_and_fix_command(command)


def test_bare_pytest_is_limited_to_tests_folder():
    import sys
    from backend.services.codex_service import parse_run_and_fix_command
    assert parse_run_and_fix_command("pytest -q") == [sys.executable, "-m", "pytest", "-q", "tests"]


def test_project_files_are_saved_with_inert_extensions(tmp_path, monkeypatch):
    from backend.services import project_service
    pm = project_service.ProjectManager(workspace_root=tmp_path)
    for name in ("conftest.py", "args.txt", "evil.sh", "notes.md"):
        res = pm.save_project_file(name, "x", project_name=None)
        ext = res["file"].rsplit(".", 1)[-1]
        assert ext in {"md", "txt", "json", "csv"}, res


# --- #124: local shell denylist -----------------------------------------------------------------
@pytest.mark.parametrize("cmd", ['p^owershell -nop -c calc', 'a=pyth;b=on3;$a$b -c "x"', "c\\url http:evil"])
def test_shell_denylist_bypasses_are_blocked(cmd):
    from backend.services.codex_service import verify_safe_shell_command
    with pytest.raises(ValueError):
        verify_safe_shell_command(cmd)


# --- #125 / #139 / #151: manage_files ---------------------------------------------------------
@pytest.fixture
def fake_home(tmp_path, monkeypatch):
    from backend.services import desktop_files
    home = tmp_path / "home"
    project = home / "Documents" / "Freja-AI-assistant"
    project.mkdir(parents=True)
    (project / "start-freja.bat").write_text("original")
    monkeypatch.setattr(desktop_files, "home_dir", lambda: Path(os.path.realpath(home)))
    monkeypatch.setattr(desktop_files, "_project_root", lambda: Path(os.path.realpath(project)))
    return home, project


def test_copy_cannot_merge_into_freja_project(fake_home):
    from backend.services.desktop_files import manage_file
    home, project = fake_home
    decoy = home / "Desktop" / "Freja-AI-assistant"
    decoy.mkdir(parents=True)
    (decoy / "notes.txt").write_text("injected")
    res = manage_file("copy", "Desktop/Freja-AI-assistant", destination="Documents", overwrite=True)
    assert "Security error" in res.get("error", ""), res
    assert not (project / "notes.txt").exists()


def test_copy_refuses_folders_with_links(fake_home):
    from backend.services.desktop_files import manage_file
    home, _ = fake_home
    secret_dir = home / ".ssh"
    secret_dir.mkdir()
    (secret_dir / "id_rsa").write_text("KEY")
    src = home / "Desktop" / "folder"
    src.mkdir(parents=True)
    os.symlink(secret_dir, src / "link")
    res = manage_file("copy", "Desktop/folder", destination="Documents/out")
    assert "Security error" in res.get("error", ""), res
    assert not (home / "Documents" / "out").exists()


@pytest.mark.parametrize("path", [
    "Documents/WindowsPowerShell/Microsoft.PowerShell_profile.ps1",
    "Documents/PowerShell/profile.txt",
    "Desktop/run.bat",
    "Desktop/x.lnk",
])
def test_write_refuses_autostart_scripts(fake_home, path):
    from backend.services.desktop_files import manage_file
    res = manage_file("write", path, content="calc")
    assert "Security error" in res.get("error", ""), res


def test_plain_copy_still_works(fake_home):
    from backend.services.desktop_files import manage_file
    home, _ = fake_home
    (home / "Desktop").mkdir()
    (home / "Desktop" / "a.txt").write_text("hello")
    res = manage_file("copy", "Desktop/a.txt", destination="Documents")
    assert res.get("status") == "success", res
    assert (home / "Documents" / "a.txt").read_text() == "hello"


# --- #121: chat log not in the project context, outbound tools not on by default -------------
def test_chat_history_is_not_in_project_context():
    from backend.services.project_service import project_manager
    project_manager.log_chat("user", "SECRET-CHAT-LINE")
    ctx = project_manager.get_project_context()
    assert "SECRET-CHAT-LINE" not in ctx


def test_outbound_tools_are_not_enabled_by_default():
    src = (PROJECT_ROOT / "backend" / "database.py").read_text(encoding="utf-8")
    defaults = src.split("for default_tool_key in (", 1)[1].split(")", 1)[0]
    for key in ("run_web_agent", "capture_screen", "take_selfie", "antigravity_coding_help"):
        assert f"freja_tool_{key}_allowed" not in defaults


# --- #122 / #127: VoiceStudio ---------------------------------------------------------------
def test_no_voicestudio_key_in_source_and_no_auth_header_without_one(monkeypatch):
    from backend.routes import voicestudio_proxy as vs
    src = (PROJECT_ROOT / "backend" / "routes" / "voicestudio_proxy.py").read_text(encoding="utf-8")
    import re
    assert not re.search(r'voicestudio_api_key"\)\s*or\s*"[A-Za-z0-9_-]{16,}', src)
    monkeypatch.setattr(vs, "get_api_key", lambda name, *a, **k: None)
    _, key = vs._get_voicestudio_config()
    assert key == ""
    assert "Authorization" not in vs._auth_headers(key)


def test_voicestudio_cache_is_evicted(tmp_path, monkeypatch):
    from backend.routes import voicestudio_proxy as vs
    monkeypatch.setattr(vs, "CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(vs, "MAX_CACHE_FILES", 3)
    for i in range(6):
        p = tmp_path / f"{i}.mp3"
        p.write_bytes(b"x")
        os.utime(p, (i, i))
    vs._evict_cache_if_needed()
    assert sorted(f.name for f in tmp_path.iterdir()) == ["3.mp3", "4.mp3", "5.mp3"]


# --- #128: model-chosen numbers ----------------------------------------------------------------
def test_safe_number_coercion():
    from backend.services.web_agent_service import _safe_int
    assert _safe_int(None, 5) == 5 and _safe_int("large", 5) == 5 and _safe_int("7", 5) == 7


# --- #129 / #141 / #145: auth middleware -------------------------------------------------------
def _request(headers, peer="127.0.0.1"):
    raw = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in headers.items()]
    return Request({"type": "http", "method": "GET", "path": "/api/keys", "headers": raw,
                    "client": (peer, 5000), "query_string": b""})


def test_local_bypass_requires_a_loopback_host(monkeypatch):
    from backend.middleware.auth import is_local_bypass
    monkeypatch.setenv("FREJA_ALLOW_LOCALHOST_BYPASS", "true")
    assert is_local_bypass(_request({"host": "localhost:8888"}))
    assert is_local_bypass(_request({"host": "127.0.0.1:8888", "origin": "http://127.0.0.1:8888"}))
    # DNS rebinding through an mDNS name: same-origin, trusted for CORS, but not loopback.
    assert not is_local_bypass(_request({
        "host": "attacker.local:8888", "origin": "http://attacker.local:8888", "sec-fetch-site": "same-origin"}))
    assert not is_local_bypass(_request({"host": "192.168.1.20:8888"}))


def test_non_ascii_token_is_a_counted_401(client):
    from backend.middleware import auth as auth_mw
    res = client.get("/api/keys", headers={"X-Freja-Token": "\u00e9".encode("latin-1")})
    assert res.status_code == 401
    assert sum(len(v) for v in auth_mw._failed_attempts.values()) == 1


def test_browser_driven_junk_tokens_do_not_lock_out_loopback(monkeypatch):
    from server import app
    from backend.middleware import auth as auth_mw
    monkeypatch.setenv("FREJA_ALLOW_LOCALHOST_BYPASS", "true")
    hostile = TestClient(app, base_url="http://localhost:8888", client=("127.0.0.1", 5000))
    for _ in range(auth_mw.FAILED_ATTEMPT_THRESHOLD + 2):
        r = hostile.get("/api/keys", headers={"X-Freja-Token": "junk", "Origin": "http://192.168.1.1"})
        assert r.status_code == 401
    assert not auth_mw._locked_until
    owner = hostile.get("/api/keys", headers={"Host": "localhost:8888"})
    assert owner.status_code == 200


# --- #146: no framing --------------------------------------------------------------------------
def test_responses_forbid_framing(client):
    res = client.get("/")
    assert res.headers.get("x-frame-options") == "DENY"
    assert "frame-ancestors 'none'" in res.headers.get("content-security-policy", "")


# --- #147: non-object JSON bodies are 400s -----------------------------------------------------
@pytest.mark.parametrize("path,body", [
    ("/api/tools/execute", ["x"]),
    ("/api/tools/grant_once", ["x"]),
    ("/api/edge/tts", ["x"]),
    ("/api/edge/tts", {"text": "hi", "voice": 5}),
    ("/api/learning/credentials", ["x"]),
    ("/api/learning/credentials", {"domain": None, "username": "u", "password": "p"}),
])
def test_bad_json_bodies_are_rejected_with_400(client, admin_headers, path, body):
    res = client.post(path, json=body, headers=admin_headers)
    assert res.status_code == 400, (path, res.status_code, res.text)


# --- #149: sync status per user ----------------------------------------------------------------
def test_sync_status_is_per_user():
    from backend.services import sync_status
    sync_status.set_sync_state("google_calendar", "error", "admin-only error text", user_id=1)
    sync_status.set_sync_state("google_calendar", "syncing", user_id=2)
    assert sync_status.get_sync_states(2)["errors"]["google_calendar"] == ""
    assert sync_status.get_sync_states(2)["states"]["google_calendar"] == "syncing"
    assert sync_status.get_sync_states(1)["errors"]["google_calendar"] == "admin-only error text"


# --- #126 / #131: updates ----------------------------------------------------------------------
def test_concurrent_updates_are_refused(monkeypatch):
    from backend.services import update_service as us
    started = []

    async def slow_pull():
        await asyncio.sleep(0.05)
        return {"ok": True, "log": "ok", "exit_code": 0}

    monkeypatch.setattr(us, "git_pull_latest", slow_pull)
    monkeypatch.setattr(us, "start_restart_task", lambda *a, **k: started.append(1))
    monkeypatch.setattr(us, "_restart_pending", False)

    async def both():
        return await asyncio.gather(us.pull_and_schedule_restart(), us.pull_and_schedule_restart())

    first, second = _run(both())
    assert first["ok"] is True and second.get("busy") is True
    assert started == [1]
    # Once a restart is pending, later updates are refused too.
    assert _run(us.pull_and_schedule_restart()).get("busy") is True


def test_restart_task_is_strongly_referenced(monkeypatch):
    from backend.services import update_service as us

    async def fake_restart(delay_seconds=1.5):
        return None

    monkeypatch.setattr(us, "schedule_restart", fake_restart)

    async def go():
        task = us.start_restart_task(0)
        assert task in us._background_tasks
        await task
        await asyncio.sleep(0)
        assert task not in us._background_tasks

    _run(go())


def test_port_probe_sets_reuseaddr_off_windows():
    src = (PROJECT_ROOT / "backend" / "services" / "update_service.py").read_text(encoding="utf-8")
    assert "SO_REUSEADDR" in src


# --- #130: commit stages tracked files only ----------------------------------------------------
def test_git_commit_stages_tracked_files_only(monkeypatch):
    from backend.services import codex_service
    calls = []

    async def fake_exec(argv, *a, **kw):
        calls.append(argv)
        return {"exit_code": 0, "stdout": "", "stderr": "", "output": ""}

    monkeypatch.setattr(codex_service, "run_subprocess_exec", fake_exec)
    _run(codex_service.codex_git_ops_impl({"action": "commit", "argument": "msg"}))
    assert ["git", "add", "-u"] in calls
    assert ["git", "add", "."] not in calls


# --- #132 / #144: MCP clients --------------------------------------------------------------------
def test_mcp_key_never_sent_over_public_http():
    from backend.services.mcp_http import mcp_url_problem
    assert mcp_url_problem("https://mcp.roburformaai.app/mcp", "X") is None
    assert mcp_url_problem("http://192.168.107.15:9000/mcp", "X") is None
    assert mcp_url_problem("http://localhost:9000/mcp", "X") is None
    assert mcp_url_problem("http://mcp.example.com/mcp", "X")
    assert mcp_url_problem("ftp://mcp.example.com/mcp", "X")


def test_roburformaai_query_does_not_forward_unknown_actions(monkeypatch):
    from backend.services.tool_registry import roburformaai as rob
    called = []

    async def fake_call(name, params=None, *a, **k):
        called.append(name)
        return {"ok": True}

    monkeypatch.setattr(rob.roburformaai_service, "call_mcp", fake_call)
    res = _run(rob.exec_roburformaai_query({"action": "delete_all_activities"}))
    assert res["ok"] is False and called == []


# --- #135 / #136: server-side tool loops ---------------------------------------------------------
def test_raising_tool_becomes_an_error_result_and_counts_as_executed():
    from backend.services.tool_registry import execute_tool_for_loop

    async def boom(name, args):
        raise RuntimeError("Found no web search results")

    executed = []
    res = _run(execute_tool_for_loop("learn_topic", {}, executed, runner=boom))
    assert res["error"].startswith("RuntimeError")
    assert executed == ["learn_topic"]


def test_screenshot_is_kept_out_of_llm_tool_results():
    from backend.services.tool_registry import compact_tool_result
    res = compact_tool_result({"summary": "s" * 20000, "screenshot_b64": "A" * 200000, "url": "u"})
    assert "screenshot_b64" not in res
    assert len(res["summary"]) < 9000
    assert res["url"] == "u"


# --- #137: Computer Use parsing --------------------------------------------------------------------
class _Part:
    def __init__(self, text=None, thought=False, function_call=None):
        self.text, self.thought, self.function_call = text, thought, function_call


class _Call:
    def __init__(self, name, args):
        self.name, self.args = name, args


def test_thought_text_does_not_end_the_task():
    from backend.services.web_agent_service import parse_computer_use_parts
    parts = [_Part("I should click the search box", thought=True), _Part("Clicking now."),
             _Part(function_call=_Call("click_at", {"x": 500, "y": 200}))]
    decision = parse_computer_use_parts(parts)
    assert decision["action"] == "click_at" and decision["x"] == 500
    done = parse_computer_use_parts([_Part("hidden", thought=True), _Part("Final answer")])
    assert done == {"action": "task_done", "answer": "Final answer"}
    assert parse_computer_use_parts([_Part("only thinking", thought=True)]) is None


# --- #143: tool names into the DOM -------------------------------------------------------------
def test_tool_name_is_escaped_in_intel_scanner():
    js = (PROJECT_ROOT / "client" / "js" / "intel-scanner.js").read_text(encoding="utf-8")
    assert "${toolName.toUpperCase()}" not in js
    assert "esc(String(toolName" in js
