"""Tests for desktop control (Windows-Use style): desktop_state, desktop_action,
run_desktop_agent, run_powershell and manage_files.

The Windows UI Automation backend is replaced by a fake that records every call, so the
validation, element numbering, agent loop and permission gating run on any OS."""

import os
from pathlib import Path

import pytest

from backend.services import desktop_files, desktop_service
from backend.services.desktop_agent_service import AGENT_SAFETY_RULES, DesktopAgent
from backend.services.desktop_service import (
    DesktopController,
    DesktopError,
    best_match,
    escape_text_for_sendkeys,
    format_desktop_state,
    is_blocked_shortcut,
    parse_start_apps_csv,
    shortcut_to_sendkeys,
)
from backend.services.tool_registry import TOOL_PERMISSION_KEYS, execute_tool

DESKTOP_TOOLS = ("desktop_state", "desktop_action", "run_desktop_agent", "run_powershell", "manage_files")


class FakeBackend:
    def __init__(self):
        self.calls = []
        self.windows = [
            {"name": "Untitled - Notepad", "status": "normal", "handle": 11, "process": "notepad.exe",
             "rect": [10, 20, 800, 600]},
            {"name": "Inbox - Outlook", "status": "maximized", "handle": 22, "process": "outlook.exe",
             "rect": [0, 0, 1920, 1040]},
        ]
        self.elements = [
            {"type": "Edit", "name": "Text editor", "value": "", "x": 400, "y": 300, "window": "Notepad"},
            {"type": "MenuItem", "name": "File", "value": "", "x": 30, "y": 45, "window": "Notepad"},
            {"type": "Button", "name": "Start", "value": "", "x": 20, "y": 1060, "window": "Taskbar"},
        ]
        self.apps = {"Notepad": "C:\\Windows\\notepad.exe", "Notepad++": "npp", "Calculator": "Microsoft.Calc!App"}

    def screen_bounds(self):
        return (0, 0, 1920, 1080)

    def cursor(self):
        return (5, 5)

    def list_windows(self):
        return [dict(w) for w in self.windows]

    def foreground_window(self):
        return {"name": "Untitled - Notepad", "handle": 11, "process": "notepad.exe", "status": "normal"}

    def interactive_elements(self, limit):
        return [dict(e) for e in self.elements[:limit]], False

    def screenshot_jpeg_b64(self):
        return "aW1n"

    def start_apps(self):
        return dict(self.apps)

    def __getattr__(self, name):  # click, send_keys, wheel, move, drag, hold_ctrl, launch, ...
        def record(*args):
            self.calls.append((name, *args))
        return record


@pytest.fixture
def fake():
    backend = FakeBackend()
    controller = DesktopController(backend_factory=lambda: backend, run_inline=True)
    return backend, controller


@pytest.fixture
def patched_controller(monkeypatch, fake):
    backend, controller = fake
    monkeypatch.setattr(desktop_service, "desktop_controller", controller)
    return backend, controller


# --- registration ------------------------------------------------------------------------
def test_desktop_tools_are_registered_with_their_own_permission_keys():
    for name in DESKTOP_TOOLS:
        assert TOOL_PERMISSION_KEYS[name] == f"freja_tool_{name}_allowed"


def test_desktop_tools_are_not_allowed_by_default():
    from backend.routes.tools import is_tool_execution_authorized
    for name in DESKTOP_TOOLS:
        assert is_tool_execution_authorized(name, {"action": "read", "path": "x"}) is False


# --- pure helpers --------------------------------------------------------------------------
def test_shortcut_to_sendkeys():
    assert shortcut_to_sendkeys("ctrl+c") == "{Ctrl}c"
    assert shortcut_to_sendkeys("Ctrl+Shift+N") == "{Ctrl}{Shift}n"
    assert shortcut_to_sendkeys("alt+tab") == "{Alt}{Tab}"
    assert shortcut_to_sendkeys("win") == "{Win}"
    assert shortcut_to_sendkeys("enter") == "{Enter}"
    assert shortcut_to_sendkeys("ctrl+plus") == "{Ctrl}{+}"
    assert shortcut_to_sendkeys("f5") == "{F5}"
    with pytest.raises(DesktopError):
        shortcut_to_sendkeys("ctrl+banana")
    with pytest.raises(DesktopError):
        shortcut_to_sendkeys("ctrl++")


def test_blocked_shortcuts():
    assert is_blocked_shortcut("ctrl+alt+delete")
    assert is_blocked_shortcut("Alt+Ctrl+Del")
    assert is_blocked_shortcut("win+l")
    assert not is_blocked_shortcut("ctrl+s")
    assert not is_blocked_shortcut("win+ctrl+left")


def test_escape_text_for_sendkeys():
    assert escape_text_for_sendkeys("a{b}c") == "a{{}b{}}c"
    assert escape_text_for_sendkeys("line1\r\nline2\tx") == "line1{Enter}line2{Tab}x"


def test_best_match():
    names = ["Notepad", "Notepad++", "Calculator", "Google Chrome"]
    assert best_match("notepad", names) == "Notepad"
    assert best_match("chrome", names) == "Google Chrome"
    assert best_match("calculater", names) == "Calculator"
    assert best_match("photoshop", names) is None


def test_parse_start_apps_csv():
    text = '"Name","AppID"\r\n"Notepad","C:\\Windows\\notepad.exe"\r\n"Calculator","Microsoft.WindowsCalculator!App"\r\n'
    assert parse_start_apps_csv(text) == {
        "Notepad": "C:\\Windows\\notepad.exe",
        "Calculator": "Microsoft.WindowsCalculator!App",
    }
    assert parse_start_apps_csv("") == {}


# --- controller ------------------------------------------------------------------------------
@pytest.mark.anyio
async def test_state_numbers_elements_and_renders_them(fake):
    _, controller = fake
    state = await controller.get_state(include_screenshot=True)
    assert [e["id"] for e in state["elements"]] == [1, 2, 3]
    assert state["attach_image"]["data"] == "aW1n"
    text = format_desktop_state(state)
    assert "Active window: Untitled - Notepad [notepad.exe]" in text
    assert "[2] MenuItem | File | 30,45" in text
    assert "Inbox - Outlook (maximized)" in text


@pytest.mark.anyio
async def test_click_by_element_number(fake):
    backend, controller = fake
    await controller.get_state()
    result = await controller.perform("click", {"element": 2, "clicks": 2})
    assert result["status"] == "success"
    assert backend.calls[-1] == ("click", 30, 45, "left", 2)


@pytest.mark.anyio
async def test_element_without_state_or_unknown_number_is_refused(fake):
    _, controller = fake
    result = await controller.perform("click", {"element": 1})
    assert "desktop_state first" in result["error"]
    await controller.get_state()
    assert "not in the latest desktop state" in (await controller.perform("click", {"element": 9}))["error"]


@pytest.mark.anyio
async def test_stale_element_numbers_expire(fake, monkeypatch):
    _, controller = fake
    await controller.get_state()
    controller._elements_at -= desktop_service.ELEMENT_CACHE_TTL + 1
    assert "desktop_state first" in (await controller.perform("click", {"element": 1}))["error"]


@pytest.mark.anyio
async def test_points_outside_the_screen_are_refused(fake):
    backend, controller = fake
    result = await controller.perform("click", {"loc": [5000, 10]})
    assert "outside the screen" in result["error"]
    assert not any(c[0] == "click" for c in backend.calls)


@pytest.mark.anyio
async def test_type_clicks_clears_types_and_presses_enter(fake):
    backend, controller = fake
    await controller.get_state()
    result = await controller.perform("type", {"element": 1, "text": "hej {du}", "clear": True, "press_enter": True})
    assert result["status"] == "success"
    assert backend.calls == [
        ("click", 400, 300, "left", 1),
        ("send_keys", "{Ctrl}a{Back}"),
        ("send_keys", "hej {{}du{}}"),
        ("send_keys", "{Enter}"),
    ]


@pytest.mark.anyio
async def test_type_into_focused_field_and_limits(fake):
    backend, controller = fake
    assert (await controller.perform("type", {"text": "abc"}))["status"] == "success"
    assert backend.calls == [("send_keys", "abc")]
    too_long = "x" * (desktop_service.MAX_TEXT_CHARS + 1)
    assert "longer than" in (await controller.perform("type", {"text": too_long}))["error"]
    assert "required" in (await controller.perform("type", {}))["error"]


@pytest.mark.anyio
async def test_scroll_drag_move_and_wait(fake):
    backend, controller = fake
    await controller.perform("scroll", {"loc": [100, 100], "direction": "left", "wheel_times": 99})
    assert backend.calls[-2:] == [("move", 100, 100), ("wheel", "left", desktop_service.MAX_WHEEL_TIMES)]
    await controller.perform("drag", {"from_loc": [10, 10], "loc": [200, 300]})
    assert backend.calls[-1] == ("drag", 10, 10, 200, 300)
    await controller.perform("move", {"loc": [7, 8]})
    assert backend.calls[-1] == ("move", 7, 8)
    assert (await controller.perform("wait", {"seconds": 0}))["status"] == "success"
    assert "direction" in (await controller.perform("scroll", {"direction": "sideways"}))["error"]


@pytest.mark.anyio
async def test_shortcut_and_blocked_shortcut(fake):
    backend, controller = fake
    assert (await controller.perform("shortcut", {"shortcut": "ctrl+s"}))["status"] == "success"
    assert backend.calls[-1] == ("send_keys", "{Ctrl}s")
    result = await controller.perform("shortcut", {"shortcut": "ctrl+alt+del"})
    assert "blocked" in result["error"]
    assert len(backend.calls) == 1


@pytest.mark.anyio
async def test_multi_select_releases_ctrl(fake):
    backend, controller = fake
    await controller.get_state()
    await controller.perform("multi_select", {"targets": [1, [50, 60]], "press_ctrl": True})
    names = [c[0] for c in backend.calls]
    assert names == ["hold_ctrl", "click", "click", "hold_ctrl"]
    assert backend.calls[0] == ("hold_ctrl", True) and backend.calls[-1] == ("hold_ctrl", False)


@pytest.mark.anyio
async def test_multi_edit_fills_each_field(fake):
    backend, controller = fake
    await controller.get_state()
    result = await controller.perform("multi_edit", {"fields": [{"element": 1, "text": "a"}, {"loc": [9, 9], "text": "b"}]})
    assert result["status"] == "success"
    assert ("send_keys", "a") in backend.calls and ("send_keys", "b") in backend.calls


@pytest.mark.anyio
async def test_launch_switch_resize_and_virtual_desktop(fake):
    backend, controller = fake
    assert (await controller.perform("launch_app", {"name": "notepad"}))["status"] == "success"
    assert backend.calls[-1] == ("launch", "C:\\Windows\\notepad.exe")
    assert "No Start menu app" in (await controller.perform("launch_app", {"name": "photoshop"}))["error"]

    assert (await controller.perform("switch_app", {"name": "outlook"}))["status"] == "success"
    assert backend.calls[-1] == ("focus_window", 22)

    assert (await controller.perform("resize_app", {"name": "notepad", "size": [640, 480]}))["status"] == "success"
    assert backend.calls[-1] == ("move_window", 11, 10, 20, 640, 480)
    assert "maximized" in (await controller.perform("resize_app", {"name": "Inbox", "size": [640, 480]}))["error"]

    assert (await controller.perform("virtual_desktop", {"operation": "next"}))["status"] == "success"
    assert backend.calls[-1] == ("send_keys", "{Win}{Ctrl}{Right}")
    assert "error" in await controller.perform("virtual_desktop", {"operation": "rename"})
    assert "Unknown desktop action" in (await controller.perform("format_disk", {}))["error"]


@pytest.mark.anyio
async def test_unsupported_host_gets_a_clear_error(monkeypatch):
    # Windows and Linux have backends; anything else (here macOS) is refused clearly.
    monkeypatch.setattr(desktop_service.os, "name", "posix")
    monkeypatch.setattr(desktop_service.sys, "platform", "darwin")
    controller = DesktopController(run_inline=True)
    with pytest.raises(DesktopError, match="only available when Freja runs on Windows or Linux"):
        await controller.get_state()


# --- tools through the registry ---------------------------------------------------------------
@pytest.mark.anyio
async def test_desktop_state_and_action_tools(patched_controller):
    backend, _ = patched_controller
    state = await execute_tool("desktop_state", {"include_screenshot": True})
    assert state["ok"] and state["element_count"] == 3
    assert "[1] Edit | Text editor" in state["state"]
    assert state["attach_image"]["mimeType"] == "image/jpeg"

    result = await execute_tool("desktop_action", {"action": "click", "element": 3})
    assert result["status"] == "success"
    assert backend.calls[-1] == ("click", 20, 1060, "left", 1)

    bad = await execute_tool("desktop_action", {"action": "explode"})
    assert "Invalid arguments" in bad["error"]


@pytest.mark.anyio
async def test_run_powershell_validation(monkeypatch):
    assert "required" in (await desktop_service.run_powershell("  "))["error"]
    monkeypatch.setattr(desktop_service.os, "name", "posix")
    result = await desktop_service.run_powershell("Get-Process")
    assert "only available" in result["error"]


# --- agent ------------------------------------------------------------------------------------
def _scripted_llm(decisions, prompts):
    queue = list(decisions)

    async def llm(prompt):
        prompts.append(prompt)
        return queue.pop(0)
    return llm


@pytest.mark.anyio
async def test_agent_runs_actions_until_done(fake, monkeypatch):
    backend, controller = fake
    monkeypatch.setattr("backend.services.desktop_agent_service.SETTLE_SECONDS", 0)
    prompts = []
    agent = DesktopAgent(controller, llm=_scripted_llm([
        {"thought": "focus the editor", "action": "type", "element": 1, "text": "Mjölk"},
        {"action": "shortcut", "shortcut": "ctrl+s"},
        {"action": "done", "answer": "Wrote the list and saved it."},
    ], prompts))
    progress = []
    result = await agent.run("Write Mjölk in Notepad and save", progress_callback=lambda *a: progress.append(a))
    assert result["finished"] is True
    assert result["answer"] == "Wrote the list and saved it."
    assert result["steps_taken"] == 2 and all(s["ok"] for s in result["steps"])
    assert ("send_keys", "Mjölk") in backend.calls and ("send_keys", "{Ctrl}s") in backend.calls
    assert AGENT_SAFETY_RULES in prompts[0]
    assert "<desktop_state>" in prompts[0] and "[1] Edit | Text editor" in prompts[0]
    assert "1. type" in prompts[1]  # history is fed back
    assert progress[-1][2] == "Desktop task finished"


@pytest.mark.anyio
async def test_agent_reports_bad_actions_and_stops_at_step_limit(fake, monkeypatch):
    backend, controller = fake
    monkeypatch.setattr("backend.services.desktop_agent_service.SETTLE_SECONDS", 0)
    agent = DesktopAgent(controller, llm=_scripted_llm([
        {"action": "run_powershell", "command": "rm -r C:\\"},
        {"action": "shortcut", "shortcut": "ctrl+alt+delete"},
    ], []))
    result = await agent.run("do something", max_steps=2)
    assert result["finished"] is False
    assert "step limit" in result["answer"]
    assert [s["ok"] for s in result["steps"]] == [False, False]
    assert backend.calls == []


@pytest.mark.anyio
async def test_agent_requires_a_task(fake):
    _, controller = fake
    assert "required" in (await DesktopAgent(controller, llm=None).run("  "))["error"]


# --- manage_files -----------------------------------------------------------------------------
@pytest.fixture
def home(tmp_path, monkeypatch):
    home_dir = tmp_path / "home"
    home_dir.mkdir()
    project = tmp_path / "freja"
    project.mkdir()
    monkeypatch.setattr(desktop_files, "home_dir", lambda: Path(os.path.realpath(home_dir)))
    monkeypatch.setattr(desktop_files, "_project_root", lambda: Path(os.path.realpath(project)))
    return home_dir


def test_files_write_read_append_list_info(home):
    mf = desktop_files.manage_file
    assert mf("write", "Desktop/list.txt", content="milk\n")["status"] == "success"
    assert "already exists" in mf("write", "Desktop/list.txt", content="x")["error"]
    assert mf("append", "Desktop/list.txt", content="bread\n")["status"] == "success"
    assert mf("read", "Desktop/list.txt")["content"] == "milk\nbread\n"
    listing = mf("list", "Desktop")
    assert listing["entries"] == [{"name": "list.txt", "type": "file", "size": 11}]
    assert mf("exists", "Desktop/nope.txt")["exists"] is False
    assert mf("info", "Desktop/list.txt")["size"] == 11


def test_files_move_copy_delete(home):
    mf = desktop_files.manage_file
    mf("write", "a.txt", content="A")
    assert mf("mkdir", "Docs")["status"] == "success"
    assert mf("copy", "a.txt", destination="Docs")["status"] == "success"
    assert (home / "Docs" / "a.txt").read_text() == "A"
    assert mf("move", "a.txt", destination="b.txt")["status"] == "success"
    assert not (home / "a.txt").exists() and (home / "b.txt").exists()
    assert "not empty" in mf("delete", "Docs")["error"]
    assert mf("delete", "Docs/a.txt")["status"] == "success"
    assert mf("delete", "Docs")["status"] == "success"
    assert "Refusing" in mf("delete", ".")["error"]


@pytest.mark.parametrize("path", [
    "../outside.txt",
    "/etc/passwd",
    "\\\\attacker\\share\\x",
    "file:///etc/passwd",
    "notes.txt:hidden",
    ".ssh/id_rsa",
    "AppData/Roaming/x.txt",
    "Documents/.git/config",
    "Documents/passwords.txt",
    "Documents/prod.env",
    "Documents/server.pem",
])
def test_files_refuse_protected_paths(home, path):
    result = desktop_files.manage_file("read", path)
    assert result["error"].startswith("Security error")


def test_files_refuse_project_folder_and_symlink_escape(home, tmp_path, monkeypatch):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "x.txt").write_text("secret")
    (home / "link").symlink_to(outside, target_is_directory=True)
    assert desktop_files.manage_file("read", "link/x.txt")["error"].startswith("Security error")
    # On Anders' computer the project lives inside the home folder.
    (home / "Freja").mkdir()
    monkeypatch.setattr(desktop_files, "_project_root", lambda: Path(os.path.realpath(home / "Freja")))
    assert "project folder" in desktop_files.manage_file("list", "Freja")["error"]


def test_files_read_rejects_binary(home):
    (home / "bin.dat").write_bytes(b"\x00\x01\x02")
    assert "binary" in desktop_files.manage_file("read", "bin.dat")["error"]


# --- permission gate --------------------------------------------------------------------------
def test_powershell_always_needs_a_fresh_grant(monkeypatch):
    import backend.routes.tools as tools_mod
    monkeypatch.setattr(tools_mod, "is_call_permanently_allowed", lambda *a, **k: True)
    assert tools_mod.is_tool_execution_authorized("run_powershell", {"command": "dir"}) is False
    tools_mod.issue_one_time_grant(tools_mod._grant_key("run_powershell", {"command": "dir"}), tools_mod.OWNER_USER_ID)
    assert tools_mod.is_tool_execution_authorized("run_powershell", {"command": "dir"}) is True
    assert tools_mod.is_tool_execution_authorized("run_powershell", {"command": "dir"}) is False


def test_manage_files_changing_actions_have_their_own_keys():
    from backend.database import set_api_key
    import backend.routes.tools as tools_mod
    assert tools_mod.action_permission_key("manage_files", {"action": "delete"}) == "freja_tool_manage_files_delete_allowed"
    assert tools_mod.action_permission_key("manage_files", {"action": "read"}) is None
    set_api_key("freja_tool_manage_files_allowed", "true")
    try:
        assert tools_mod.is_tool_execution_authorized("manage_files", {"action": "read"}) is True
        assert tools_mod.is_tool_execution_authorized("manage_files", {"action": "delete"}) is False
    finally:
        set_api_key("freja_tool_manage_files_allowed", "false")


def test_client_mirrors_the_new_gates():
    js = (Path(__file__).resolve().parent.parent / "client" / "js" / "ui-tools.js").read_text(encoding="utf-8")
    assert '"manage_files": ["write", "append", "mkdir", "delete", "move", "copy"]' in js
    assert 'ALWAYS_CONFIRM_TOOLS = ["run_powershell", "run_shell"]' in js
