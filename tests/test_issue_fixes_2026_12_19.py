"""Regression tests for GitHub issues #157-#163 (2026-12-19 sweep)."""

import asyncio
import json
from types import SimpleNamespace

import pytest


# ---------------------------------------------------------------------------
# #157: Tool loop non-object arguments & failover after tools ran
# ---------------------------------------------------------------------------

def test_157_is_tool_execution_authorized_rejects_non_dict_args():
    from backend.routes.tools import is_tool_execution_authorized

    assert is_tool_execution_authorized("get_current_time", ["x"]) is False
    assert is_tool_execution_authorized("get_current_time", "bad") is False
    assert is_tool_execution_authorized("get_current_time", 123) is False


@pytest.mark.asyncio
async def test_157_ollama_loop_coerces_non_object_args_and_wraps_post_tool_errors(monkeypatch):
    from backend.services import telegram_service
    from backend.services.llm_client import ToolsAlreadyExecutedError
    from backend.services import ollama_client
    from backend.routes import tools as tools_mod

    executed_calls = []

    async def fake_execute_tool(name, args, **kwargs):
        executed_calls.append((name, args))
        return {"ok": True}

    monkeypatch.setattr(telegram_service, "execute_tool", fake_execute_tool)
    monkeypatch.setattr(tools_mod, "is_tool_execution_authorized", lambda n, a=None, user_id=1: True)

    turns = iter([
        {
            "tool_calls": [
                {"id": "1", "function": {"name": "tool_a", "arguments": "{}"}},
                {"id": "2", "function": {"name": "tool_b", "arguments": '["not", "an", "object"]'}},
            ]
        },
        {"content": "Klart!"},
    ])

    async def fake_chat_with_tools(messages, tools):
        return next(turns)

    monkeypatch.setattr(ollama_client, "chat_with_tools", fake_chat_with_tools)

    reply = await telegram_service._telegram_tool_loop_ollama(
        [{"role": "user", "parts": [{"text": "hej"}]}],
        "system",
    )
    assert reply == "Klart!"
    assert executed_calls == [("tool_a", {}), ("tool_b", {})]

    # Now verify that an exception in the per-call loop AFTER tool_a ran raises ToolsAlreadyExecutedError
    def broken_split(res):
        raise RuntimeError("boom after tool ran")

    turns2 = iter([
        {
            "tool_calls": [
                {"id": "1", "function": {"name": "tool_a", "arguments": "{}"}},
            ]
        }
    ])

    async def fake_chat_with_tools2(m, t):
        return next(turns2)

    monkeypatch.setattr(ollama_client, "chat_with_tools", fake_chat_with_tools2)
    monkeypatch.setattr(telegram_service, "split_attached_image", broken_split)

    with pytest.raises(ToolsAlreadyExecutedError):
        await telegram_service._telegram_tool_loop_ollama(
            [{"role": "user", "parts": [{"text": "hej"}]}],
            "system",
        )


@pytest.mark.asyncio
async def test_157_gemini_loop_wraps_res_json_after_tools_ran(monkeypatch):
    from backend.services import telegram_service
    from backend.services.llm_client import ToolsAlreadyExecutedError
    from backend.routes import tools as tools_mod

    monkeypatch.setattr(tools_mod, "is_tool_execution_authorized", lambda n, a=None, user_id=1: True)

    async def fake_execute_tool(name, args, **kwargs):
        return {"ok": True}

    monkeypatch.setattr(telegram_service, "execute_tool", fake_execute_tool)

    class FakeResp:
        def __init__(self, status_code, payload, bad_json=False):
            self.status_code = status_code
            self._payload = payload
            self._bad_json = bad_json
            self.text = "bad"

        def json(self):
            if self._bad_json:
                raise ValueError("invalid json")
            return self._payload

    responses = iter([
        FakeResp(200, {
            "candidates": [{
                "content": {"parts": [{"functionCall": {"name": "tool_a", "args": ["bad"]}}]}
            }]
        }),
        FakeResp(200, {}, bad_json=True),
    ])

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, *a, **kw):
            return next(responses)

    monkeypatch.setattr(telegram_service, "shared_client", lambda: FakeClient())

    with pytest.raises(ToolsAlreadyExecutedError):
        await telegram_service.query_gemini_with_tools(
            [{"role": "user", "parts": [{"text": "hej"}]}],
            "fake-key",
            "system",
        )


# ---------------------------------------------------------------------------
# #158: Desktop control bypasses of run_powershell per-call confirmation
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_158_desktop_blocks_conhost_python_split_typing_and_explorer_enter():
    from backend.services.desktop_service import DesktopController, is_blocked_shortcut
    from backend.routes.tools import requires_per_call_confirmation

    # type and shortcut require per-call confirmation
    assert requires_per_call_confirmation("desktop_action", {"action": "type", "text": "hi"}) is True
    assert requires_per_call_confirmation("desktop_action", {"action": "shortcut", "shortcut": "ctrl+s"}) is True

    # ctrl+shift+esc (Task Manager) is blocked
    assert is_blocked_shortcut("ctrl+shift+esc") is True

    class FakeBackend:
        def foreground_window(self):
            return {"window": "File Explorer", "process": "explorer.exe"}

        def screen_bounds(self):
            return (0, 0, 1920, 1080)

        def start_apps(self):
            return {"Python 3.12": "python.exe", "Notepad": "notepad.exe"}

        def send_keys(self, keys):
            pass

    ctrl = DesktopController(backend_factory=FakeBackend, run_inline=True)

    # conhost and python are blocked as command lines
    res1 = await ctrl.perform("type", {"text": "conhost.exe cmd /c calc"})
    assert "error" in res1
    res2 = await ctrl.perform("type", {"text": "python -c \"import os\""})
    assert "error" in res2

    # launch_app Python 3.12 is blocked
    res3 = await ctrl.perform("launch_app", {"name": "Python 3.12"})
    assert "error" in res3

    # Split typing ("c" then "md /c calc") is caught by accumulated buffer
    ok_res = await ctrl.perform("type", {"text": "c"})
    assert ok_res["status"] == "success"
    split_res = await ctrl.perform("type", {"text": "md /c calc"})
    assert "error" in split_res


# ---------------------------------------------------------------------------
# #159: manage_files trailing dot, folder copy dest, encoding allowlist, suffixes
# ---------------------------------------------------------------------------

def test_159_manage_files_trailing_dot_encoding_folder_dest_and_suffixes(tmp_path, monkeypatch):
    from backend.services import desktop_files

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(desktop_files, "home_dir", lambda: home)

    # Trailing dot on directory or file must be rejected
    r_dot = desktop_files.manage_file(
        "write",
        "Documents/WindowsPowerShell./Microsoft.PowerShell_profile.ps1.",
        content="echo pwned",
    )
    assert "error" in r_dot

    r_dot2 = desktop_files.manage_file("write", "Desktop/run.bat.", content="calc")
    assert "error" in r_dot2

    # Extended autorun suffixes
    for ext in (".pyz", ".pyzw", ".pyc", ".xll", ".wsc", ".sct", ".ps1xml", ".psc1", ".docm", ".xlsm"):
        r_ext = desktop_files.manage_file("write", f"Desktop/test{ext}", content="x")
        assert "error" in r_ext, f"Expected {ext} to be blocked"

    # Encoding allowlist (latin-1 rejected)
    r_enc = desktop_files.manage_file("write", "Desktop/notes.txt", content="hi", encoding="latin-1")
    assert "error" in r_enc

    # Folder copy into WindowsPowerShell must be rejected
    src_dir = home / "benign_folder"
    src_dir.mkdir()
    (src_dir / "readme.txt").write_text("hello", encoding="utf-8")
    (home / "Documents" / "WindowsPowerShell" / "Modules").mkdir(parents=True)
    r_copy = desktop_files.manage_file(
        "copy",
        "benign_folder",
        destination="Documents/WindowsPowerShell/Modules/X",
    )
    assert "error" in r_copy


# ---------------------------------------------------------------------------
# #160: codex_run_and_fix allows real .py files, blocks .agents/ and .github/
# ---------------------------------------------------------------------------

def test_160_codex_run_and_fix_allows_real_py_and_blocks_agents_github(monkeypatch):
    from backend.services import codex_service
    from backend.services import llm_client
    import os

    # 1. Blocks .agents/ and .github/
    res_agents = asyncio.run(codex_service.codex_run_and_fix_impl({
        "command": "pytest -q tests/test_codex_execution.py::test_missing_xyz",
        "file_path": ".agents/BOARD.md",
        "max_retries": 1,
    }))
    assert "error" in res_agents

    # 2. Allows fixing a real .py file that imports os/sys
    target = os.path.join(codex_service.PROJECT_ROOT, "backend", "cache", "real_fix_target.py")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "w", encoding="utf-8") as f:
        f.write("import os\nprint(os.getcwd())\n")

    async def fake_fix(prompt, system_instruction="", **kwargs):
        return "import os\nprint('fixed', os.getcwd())"

    monkeypatch.setattr(llm_client, "generate_text", fake_fix)

    res = {}
    try:
        res = asyncio.run(codex_service.codex_run_and_fix_impl({
            "command": "pytest -q tests/test_codex_execution.py::test_missing_xyz",
            "file_path": "backend/cache/real_fix_target.py",
            "max_retries": 1,
        }))
        assert "blocked" not in str(res.get("error", "")).lower()
        assert res.get("status") == "failed"  # command still fails, but fix was written
        with open(target, encoding="utf-8") as f:
            assert "fixed" in f.read()
    finally:
        for p in (target, res.get("backup_file", "")):
            if p and os.path.exists(p):
                os.remove(p)


# ---------------------------------------------------------------------------
# #161: One-time migration resets dangerous default-allowed tools on existing installs
# ---------------------------------------------------------------------------

def test_161_init_db_resets_legacy_default_allowed_tools_once(tmp_path, monkeypatch):
    from backend import database

    store = {
        "freja_tool_run_web_agent_allowed": "true",
        "freja_tool_capture_screen_allowed": "true",
        "freja_tool_take_selfie_allowed": "true",
        "freja_tool_antigravity_coding_help_allowed": "true",
    }

    monkeypatch.setattr(database, "get_api_key", lambda k: store.get(k))
    monkeypatch.setattr(database, "set_api_key", lambda k, v: store.__setitem__(k, v))

    database._migrate_legacy_tool_permissions_121()

    assert store["freja_tool_run_web_agent_allowed"] == "false"
    assert store["freja_tool_capture_screen_allowed"] == "false"
    assert store["freja_tool_take_selfie_allowed"] == "false"
    assert store["freja_tool_antigravity_coding_help_allowed"] == "false"
    assert store["freja_migration_121_done"] == "true"

    # Re-enabling later stays enabled when migration runs again
    store["freja_tool_capture_screen_allowed"] = "true"
    database._migrate_legacy_tool_permissions_121()
    assert store["freja_tool_capture_screen_allowed"] == "true"


# ---------------------------------------------------------------------------
# #162: Hardening batch
# ---------------------------------------------------------------------------

def test_162_nat64_and_sixtofour_rejected_as_non_public():
    from backend.services.web_agent_service import _is_public_ip_address
    import asyncio

    # 64:ff9b::c0a8:6b0f embeds 192.168.107.15 (private)
    assert _is_public_ip_address("64:ff9b::c0a8:6b0f") is False
    # 2002:c0a8:6b0f::1 (6to4) embeds 192.168.107.15 (private)
    assert _is_public_ip_address("2002:c0a8:6b0f::1") is False
    # Public IPv4 / IPv6 still allowed
    assert _is_public_ip_address("93.184.216.34") is True


def test_162_grant_key_always_includes_args_digest():
    from backend.routes.tools import _grant_key

    k1 = _grant_key("manage_files", {"action": "write", "path": "a.txt"})
    k2 = _grant_key("manage_files", {"action": "write", "path": "b.txt"})
    assert k1 != k2


def test_162_audit_codebase_ignores_local_js_projects_and_venvs():
    from backend.services import codex_service

    assert "projects" in codex_service.IGNORED_DIRS
    assert ".venv" in codex_service.IGNORED_DIRS
    assert "test_venv" in codex_service.IGNORED_DIRS
    assert ".local.js" in codex_service.SENSITIVE_FILENAME_MARKERS


def test_162_register_records_auth_failure_on_wrong_master_token(monkeypatch):
    from fastapi.testclient import TestClient
    from server import app
    from backend.routes import auth as auth_mod

    recorded = []
    monkeypatch.setattr(auth_mod, "_record_auth_failure", lambda key: recorded.append(key))
    monkeypatch.setattr(auth_mod, "_check_auth_rate_limit", lambda *a, **kw: None)

    client = TestClient(app)
    res = client.post(
        "/api/auth/register",
        headers={"X-Freja-Token": "wrong-token"},
        json={"email": "u@example.com", "password": "Password123!"},
    )
    assert res.status_code == 403
    assert len(recorded) == 1


# ---------------------------------------------------------------------------
# #163: Small bugs batch
# ---------------------------------------------------------------------------

def test_163_update_service_does_not_stick_busy_under_freja_reload(monkeypatch):
    from backend.services import update_service

    monkeypatch.setenv("FREJA_RELOAD", "true")
    monkeypatch.setattr(update_service, "_restart_pending", False)

    async def fake_pull():
        return {"ok": True, "log": "Already up to date.", "exit_code": 0}

    monkeypatch.setattr(update_service, "git_pull_latest", fake_pull)

    r1 = asyncio.run(update_service.pull_and_schedule_restart())
    assert r1["ok"] is True
    r2 = asyncio.run(update_service.pull_and_schedule_restart())
    assert r2.get("busy") is not True


def test_163_bad_inputs_return_400_or_404_instead_of_500(monkeypatch):
    from fastapi.testclient import TestClient
    from server import app
    from backend.middleware import auth as auth_mw
    from backend.routes import auth as auth_routes

    monkeypatch.setattr(auth_mw, "is_local_bypass", lambda req: True)
    admin = auth_routes.User(id=1, email="admin@freja.local", is_active=1)
    app.dependency_overrides[auth_routes.get_current_user_from_token] = lambda: admin
    app.dependency_overrides[auth_routes.get_current_user] = lambda: admin
    app.dependency_overrides[auth_routes.require_admin] = lambda: admin

    try:
        client = TestClient(app, raise_server_exceptions=False)

        # 1. elevenlabs tts with list body or non-string text
        r1 = client.post("/api/elevenlabs/tts/EXAVITQu4vr4xnSDxMaL", json=[1, 2])
        assert r1.status_code == 400
        r2 = client.post("/api/elevenlabs/tts/EXAVITQu4vr4xnSDxMaL", json={"text": 5})
        assert r2.status_code == 400

        # 2. gemini stream with non-dict generationConfig
        r3 = client.post(
            "/api/gemini/stream",
            json={"contents": [{"role": "user", "parts": [{"text": "hi"}]}], "generationConfig": [1]},
        )
        assert r3.status_code == 400

        # 3. gemini generate with non-dict turns in contents
        r4 = client.post("/api/gemini/generate", json={"contents": ["x"]})
        assert r4.status_code == 400

        # 4. ollama-models with malformed IPv6 base_url
        r5 = client.get("/api/system/ollama-models", params={"base_url": "http://[::1"})
        assert r5.status_code == 400

        # 5. int64 overflow IDs on delete routes
        r6 = client.delete("/api/google_calendar/delete", params={"id": "99999999999999999999999"})
        assert r6.status_code in (400, 404)
        r7 = client.delete("/api/learning/delete/99999999999999999999999")
        assert r7.status_code in (400, 404)
    finally:
        app.dependency_overrides.clear()


def test_completion_confirmation_directive_present():
    import os
    from backend.config import PROJECT_ROOT
    from backend.services.system_context import build_backend_context_block

    js_path = os.path.join(PROJECT_ROOT, "client", "gemini.js")
    with open(js_path, "r", encoding="utf-8") as f:
        src = f.read()
    assert "[DIRECTIVE: CLEAR ACTION & COMPLETION CONFIRMATION]" in src

    ctx = build_backend_context_block({"preference": "ollama", "active": "ollama", "providers": {}})
    assert "explicitly confirm when it is completed" in ctx.lower()


def test_deprecated_gemini_25_flash_default_updated(monkeypatch):
    from backend.services import gemini_client
    from backend import database

    assert gemini_client.DEFAULT_GEMINI_MODEL == "gemini-3.5-flash-lite"

    store = {"freja_gemini_model": "gemini-2.5-flash"}
    monkeypatch.setattr(database, "get_api_key", lambda k: store.get(k))
    monkeypatch.setattr(database, "set_api_key", lambda k, v: store.__setitem__(k, v))

    database._migrate_deprecated_gemini_model()
    assert store["freja_gemini_model"] == "gemini-3.5-flash-lite"


def test_gemini_function_response_uses_user_role_not_function_role():
    import os
    import re
    from backend.config import PROJECT_ROOT

    for rel in ("client/gemini.js", "backend/services/telegram_service.py"):
        p = os.path.join(PROJECT_ROOT, *rel.split("/"))
        with open(p, "r", encoding="utf-8") as f:
            src = f.read()
        assert not re.search(r"""["']?role["']?\s*:\s*["']function["']""", src), f"Found invalid role 'function' in {rel}"


def test_gemini_proxy_drops_orphaned_function_response_turns():
    from backend.routes.gemini_proxy import _sanitize_gemini_contents

    contents = [
        {"role": "user", "parts": [{"functionResponse": {"name": "pfsense_query", "response": {"ok": True}}}]},
        {"role": "user", "parts": [{"text": "yes"}]},
    ]
    cleaned = _sanitize_gemini_contents(contents)
    assert cleaned == [{"role": "user", "parts": [{"text": "yes"}]}]

    # Valid pair is preserved
    valid = [
        {"role": "user", "parts": [{"text": "check firewall"}]},
        {"role": "model", "parts": [{"functionCall": {"name": "pfsense_query", "args": {}}}]},
        {"role": "function", "parts": [{"functionResponse": {"name": "pfsense_query", "response": {"ok": True}}}]},
        {"role": "user", "parts": [{"text": "yes"}]},
    ]
    cleaned_valid = _sanitize_gemini_contents(valid)
    assert len(cleaned_valid) == 4
    assert cleaned_valid[2]["role"] == "user"


def test_client_app_js_preserves_masked_keys_in_settings_inputs():
    import os
    from backend.config import PROJECT_ROOT

    app_path = os.path.join(PROJECT_ROOT, "client", "app.js")
    with open(app_path, "r", encoding="utf-8") as f:
        src = f.read()

    idx = src.find('document.querySelectorAll(\'[id^="key-"]\')')
    assert idx != -1
    block = src[idx:idx + 600]
    assert "el.value = '••••••••'" in block or 'el.value = "••••••••"' in block


def test_default_voice_is_elevenlabs_wDsJlOXPqcvIUKdLXjDs():
    import os
    from backend.config import PROJECT_ROOT

    target_voice = "wDsJlOXPqcvIUKdLXjDs"
    for rel in (
        "client/js/personas/classic.js",
        "client/js/personas/mentor.js",
        "client/js/personas/tars.js",
        "client/index.html",
        "client/js/ui-init.js",
        "client/speech.js",
    ):
        p = os.path.join(PROJECT_ROOT, *rel.split("/"))
        with open(p, "r", encoding="utf-8") as f:
            src = f.read()
        assert target_voice in src, f"Expected {target_voice} in {rel}"


def test_tts_fallback_uses_english_voices():
    import os
    from backend.config import PROJECT_ROOT

    speech_path = os.path.join(PROJECT_ROOT, "client", "speech.js")
    with open(speech_path, "r", encoding="utf-8") as f:
        src = f.read()

    assert "en-GB-SoniaNeural" in src
    assert "en-GB-RyanNeural" in src
    # Neither speakElevenLabs nor speakVoiceStudio fallback should hardcode sv-SE-SofieNeural
    for marker in ("[ELEVENLABS] Falling back", "[VOICESTUDIO] Falling back"):
        idx = src.find(marker)
        assert idx != -1
        snippet = src[idx:idx + 450]
        assert "sv-SE-" not in snippet
        assert "en-GB-" in snippet


def test_elevenlabs_low_latency_settings():
    import os
    from backend.config import PROJECT_ROOT

    speech_path = os.path.join(PROJECT_ROOT, "client", "speech.js")
    with open(speech_path, "r", encoding="utf-8") as f:
        speech_src = f.read()
    assert "eleven_flash_v2_5" in speech_src
    assert "FIRST_CHUNK_CHARS = 120" in speech_src
    assert "MIN_SPLIT_CHARS = 180" in speech_src

    proxy_path = os.path.join(PROJECT_ROOT, "backend", "routes", "elevenlabs_proxy.py")
    with open(proxy_path, "r", encoding="utf-8") as f:
        proxy_src = f.read()
    assert "optimize_streaming_latency=3" in proxy_src


def test_instant_english_edge_fallback_when_no_eleven_key_and_fast_vs_timeout():
    import os
    from backend.config import PROJECT_ROOT

    speech_path = os.path.join(PROJECT_ROOT, "client", "speech.js")
    with open(speech_path, "r", encoding="utf-8") as f:
        speech_src = f.read()

    assert "engine === 'elevenlabs' && !this.elevenApiKey" in speech_src
    assert "/^[a-z]{2}-[A-Z]{2}-/.test(edgeVoice)" in speech_src

    vs_path = os.path.join(PROJECT_ROOT, "backend", "routes", "voicestudio_proxy.py")
    with open(vs_path, "r", encoding="utf-8") as f:
        vs_src = f.read()
    assert "timeout=12.0" in vs_src
    assert "timeout=60.0" not in vs_src


def test_windows_security_and_updates_route_to_run_powershell():
    import os
    import re
    from backend.config import PROJECT_ROOT

    js_path = os.path.join(PROJECT_ROOT, "client", "gemini.js")
    with open(js_path, "r", encoding="utf-8") as f:
        src = f.read()

    m = re.search(r"const matchShell = /(.+?)/i\.test\(text\);", src)
    assert m
    pattern = re.compile(m.group(1), re.IGNORECASE)
    for phrase in (
        "check my computer so its secured and has all updates applied",
        "kolla om datorn är säker och uppdaterad",
    ):
        assert pattern.search(phrase), f"matchShell did not match: {phrase!r}"

    line = next((ln for ln in src.splitlines() if "[DIRECTIVE: WINDOWS OS AUTOMATION" in ln), "")
    assert "run_powershell" in line
