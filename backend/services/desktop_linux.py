"""Linux desktop backend for desktop control (the Linux counterpart of `_WindowsBackend`).

Same contract as the Windows backend in desktop_service.py, so desktop_state,
desktop_action and run_desktop_agent work unchanged on a Linux desktop:

  - Interactive elements come from AT-SPI, the Linux accessibility API (what Orca and other
    screen readers use), through PyGObject (`gi.repository.Atspi`). It is optional: without
    it Freja still lists windows and can act on [x, y] points from a screenshot.
  - Mouse, keyboard and window management use `xdotool` and `wmctrl` on an X11 session.
    Wayland does not let one program read or drive other programs' windows, so a Wayland
    session gets a clear error that explains how to log in with X11 ("Xorg") instead.
  - Applications come from the freedesktop `.desktop` entries (the application menu) and are
    started with `gio launch` / `gtk-launch`, never through a shell.

Pure helpers (key-name translation and the parsers for xdotool, wmctrl and .desktop
files) are platform independent and unit tested.
"""

from __future__ import annotations

import configparser
import glob
import logging
import os
import shutil
import subprocess
import time
from typing import Optional

logger = logging.getLogger("freja.desktop.linux")

COMMAND_TIMEOUT = 8
TYPE_DELAY_MS = 12

INSTALL_HINT = (
    "On Ubuntu/Debian install them with 'sudo apt install xdotool wmctrl' "
    "(and 'python3-gi gir1.2-atspi-2.0' for the element list)."
)

# AT-SPI roles a user can act on (Atspi role names, lower case).
INTERACTIVE_ROLES = frozenset({
    "push button", "toggle button", "check box", "radio button", "combo box", "entry",
    "text", "password text", "link", "menu item", "check menu item", "radio menu item",
    "menu", "list item", "page tab", "tree item", "table cell", "slider", "spin button",
    "split button", "toolbar button", "button", "document web", "document text",
    "terminal", "icon", "table column header", "column header", "editbar",
})
TEXT_ROLES = frozenset({"entry", "text", "combo box", "editbar"})

# xdotool key names for the shortcut words the tools accept.
XDOTOOL_KEYS = {
    "ctrl": "ctrl", "control": "ctrl", "alt": "alt", "option": "alt", "shift": "shift",
    "win": "super", "windows": "super", "super": "super", "command": "super", "cmd": "super",
    "meta": "super", "enter": "Return", "return": "Return", "esc": "Escape", "escape": "Escape",
    "tab": "Tab", "space": "space", "backspace": "BackSpace", "back": "BackSpace",
    "delete": "Delete", "del": "Delete", "insert": "Insert", "ins": "Insert",
    "home": "Home", "end": "End", "pageup": "Prior", "pgup": "Prior",
    "pagedown": "Next", "pgdn": "Next", "up": "Up", "down": "Down", "left": "Left",
    "right": "Right", "capslock": "Caps_Lock", "printscreen": "Print", "prtsc": "Print",
    "sysrq": "Sys_Req", "apps": "Menu", "menu": "Menu", "plus": "plus",
    **{f"f{i}": f"F{i}" for i in range(1, 13)},
}
_PUNCTUATION_KEYS = {
    ",": "comma", ".": "period", "/": "slash", ";": "semicolon", "'": "apostrophe",
    "[": "bracketleft", "]": "bracketright", "\\": "backslash", "-": "minus", "=": "equal",
    "`": "grave", " ": "space",
}


class LinuxDesktopError(Exception):
    """Raised for missing tools / unsupported sessions; mapped to DesktopError by the caller."""


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------
def shortcut_to_xdotool(shortcut: str) -> str:
    """'ctrl+shift+n' -> 'ctrl+shift+n', 'win' -> 'super', 'enter' -> 'Return'."""
    raw = (shortcut or "").strip()
    if not raw:
        raise LinuxDesktopError("The shortcut is empty.")
    parts = [p.strip() for p in raw.split("+")]
    if any(not p for p in parts):
        raise LinuxDesktopError(f"Invalid shortcut '{shortcut}'. Combine keys with '+', e.g. 'ctrl+c'.")
    out = []
    for part in parts:
        low = part.lower()
        if low in XDOTOOL_KEYS:
            out.append(XDOTOOL_KEYS[low])
        elif len(part) == 1 and part.isalnum():
            out.append(part.lower())
        elif part in _PUNCTUATION_KEYS:
            out.append(_PUNCTUATION_KEYS[part])
        else:
            raise LinuxDesktopError(f"Unknown key '{part}' in shortcut '{shortcut}'.")
    return "+".join(out)


def parse_xdotool_shell(text: str) -> dict:
    """Parses `xdotool ... --shell` output (KEY=VALUE lines)."""
    out = {}
    for line in (text or "").splitlines():
        if "=" in line:
            key, _, value = line.partition("=")
            out[key.strip()] = value.strip()
    return out


def parse_wmctrl_windows(text: str) -> list[dict]:
    """Parses `wmctrl -lpG`: id desktop pid x y w h host title..."""
    windows = []
    for line in (text or "").splitlines():
        parts = line.split(None, 8)
        if len(parts) < 8:
            continue
        try:
            handle = int(parts[0], 16)
            desktop, pid = int(parts[1]), int(parts[2])
            x, y, w, h = (int(v) for v in parts[3:7])
        except ValueError:
            continue
        title = parts[8].strip() if len(parts) > 8 else ""
        windows.append({"handle": handle, "desktop": desktop, "pid": pid,
                        "rect": [x, y, w, h], "name": title})
    return windows


def parse_wmctrl_desktops(text: str) -> tuple[int, int]:
    """Parses `wmctrl -d` into (current index, count)."""
    current, count = 0, 0
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) >= 2:
            count += 1
            if parts[1] == "*":
                try:
                    current = int(parts[0])
                except ValueError:
                    pass
    return current, count


def parse_desktop_entry(text: str, lang: str = "") -> Optional[dict]:
    """Parses a .desktop file. Returns {names, exec, terminal} for a launchable application,
    None for anything hidden, broken or not an application."""
    parser = configparser.RawConfigParser(interpolation=None, strict=False)
    parser.optionxform = str  # keep Name[sv] etc. case-sensitive
    try:
        parser.read_string(text or "")
    except configparser.Error:
        return None
    if not parser.has_section("Desktop Entry"):
        return None
    entry = parser["Desktop Entry"]
    if entry.get("Type", "").strip() != "Application":
        return None
    if entry.get("NoDisplay", "").strip().lower() == "true" or entry.get("Hidden", "").strip().lower() == "true":
        return None
    name = entry.get("Name", "").strip()
    exec_line = entry.get("Exec", "").strip()
    if not name or not exec_line:
        return None
    names = [name]
    for key in (f"Name[{lang}]", f"Name[{lang.split('_')[0]}]") if lang else ():
        localized = entry.get(key, "").strip()
        if localized and localized not in names:
            names.append(localized)
    return {
        "names": names,
        "exec": exec_line,
        "terminal": entry.get("Terminal", "").strip().lower() == "true",
        "categories": entry.get("Categories", ""),
    }


def exec_program(exec_line: str) -> str:
    """Base name of the program a .desktop Exec line starts (skipping env/flatpak wrappers)."""
    tokens = [t for t in (exec_line or "").split() if not t.startswith("%")]
    while tokens and (tokens[0] == "env" or "=" in tokens[0] and not tokens[0].startswith("/")):
        tokens.pop(0)
    if tokens and os.path.basename(tokens[0]) in ("flatpak", "snap") and len(tokens) > 1:
        # flatpak run org.gnome.Terminal  /  snap run foo
        rest = [t for t in tokens[1:] if not t.startswith("-") and t != "run"]
        return rest[0].lower() if rest else ""
    return os.path.basename(tokens[0]).lower() if tokens else ""


def application_dirs() -> list[str]:
    data_home = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    data_dirs = (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    dirs = [data_home] + data_dirs + [
        "/var/lib/flatpak/exports/share",
        os.path.expanduser("~/.local/share/flatpak/exports/share"),
    ]
    out = [os.path.join(d, "applications") for d in dirs if d]
    out.append("/var/lib/snapd/desktop/applications")
    seen, unique = set(), []
    for d in out:
        if d not in seen:
            seen.add(d)
            unique.append(d)
    return unique


def scan_applications(dirs: list[str] = None, lang: str = "") -> dict[str, dict]:
    """{display name: {"path", "exec", "terminal"}} for every launchable application.
    Earlier directories win (user entries override system ones, as in the menu)."""
    apps: dict[str, dict] = {}
    seen_ids = set()
    for directory in dirs if dirs is not None else application_dirs():
        for path in sorted(glob.glob(os.path.join(directory, "**", "*.desktop"), recursive=True)):
            desktop_id = os.path.relpath(path, directory).replace(os.sep, "-")
            if desktop_id in seen_ids:
                continue
            seen_ids.add(desktop_id)
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as fh:
                    entry = parse_desktop_entry(fh.read(), lang)
            except OSError:
                continue
            if not entry:
                continue
            for name in entry["names"]:
                apps.setdefault(name, {"path": path, "exec": entry["exec"], "terminal": entry["terminal"]})
    return apps


def process_name(pid: int) -> str:
    """Executable name of a process. /proc/<pid>/comm is cut at 15 characters
    ('gnome-terminal-'), so the exe link and the command line come first."""
    if not pid:
        return ""
    try:
        return os.path.basename(os.readlink(f"/proc/{pid}/exe")).lower()
    except OSError:
        pass
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as fh:
            first = fh.read().split(b"\x00", 1)[0].decode("utf-8", "replace")
        if first:
            return os.path.basename(first).lower()
    except OSError:
        pass
    try:
        with open(f"/proc/{pid}/comm", "r", encoding="utf-8") as fh:
            return fh.read().strip().lower()
    except OSError:
        return ""


def session_problem() -> Optional[str]:
    """Why desktop control cannot work in this session, or None."""
    if not os.environ.get("DISPLAY"):
        return ("No graphical session is visible to Freja (DISPLAY is not set). Start Freja from "
                "inside your desktop session, or set DISPLAY and XAUTHORITY for its service.")
    if (os.environ.get("XDG_SESSION_TYPE") or "").lower() == "wayland" and \
            os.environ.get("FREJA_DESKTOP_ALLOW_XWAYLAND", "").lower() != "true":
        return ("This is a Wayland session. Wayland does not let Freja read or control other "
                "programs' windows. Log out and choose an X11 session (e.g. 'Ubuntu on Xorg' via "
                "the gear icon on the login screen), then restart Freja.")
    missing = [tool for tool in ("xdotool", "wmctrl") if not shutil.which(tool)]
    if missing:
        return f"Desktop control on Linux needs {' and '.join(missing)}. {INSTALL_HINT}"
    return None


# ---------------------------------------------------------------------------
# Backend
# ---------------------------------------------------------------------------
class LinuxBackend:
    """X11 desktop backend. Every method may block; the controller runs it on its own thread."""

    platform = "linux"

    def __init__(self):
        problem = session_problem()
        if problem:
            raise LinuxDesktopError(problem)
        self._atspi = None
        self.elements_unavailable_reason = None
        try:
            import gi
            gi.require_version("Atspi", "2.0")
            from gi.repository import Atspi
            self._atspi = Atspi
        except Exception as exc:  # ImportError, ValueError (typelib missing)
            self.elements_unavailable_reason = (
                "The accessibility element list is unavailable (AT-SPI/PyGObject missing: "
                f"{type(exc).__name__}). Use include_screenshot and [x, y] points, or install "
                "'python3-gi gir1.2-atspi-2.0' and run Freja's venv with --system-site-packages."
            )
            logger.warning("[DESKTOP-LINUX] %s", self.elements_unavailable_reason)
        self._lang = (os.environ.get("LANG") or "").split(".")[0]

    def platform_name(self) -> str:
        return "linux"

    # --- process helpers ---
    def _run(self, *args: str, timeout: float = COMMAND_TIMEOUT, check: bool = True) -> str:
        try:
            result = subprocess.run(list(args), capture_output=True, timeout=timeout, text=True)
        except FileNotFoundError:
            raise LinuxDesktopError(f"'{args[0]}' is not installed. {INSTALL_HINT}")
        except subprocess.TimeoutExpired:
            raise LinuxDesktopError(f"'{args[0]}' did not answer within {timeout:g} seconds.")
        if check and result.returncode != 0:
            raise LinuxDesktopError(f"{args[0]} failed: {(result.stderr or result.stdout).strip()[:200]}")
        return result.stdout

    # --- screen / cursor ---
    def screen_bounds(self) -> tuple[int, int, int, int]:
        out = self._run("xdotool", "getdisplaygeometry").split()
        return 0, 0, int(out[0]), int(out[1])

    def cursor(self) -> tuple[int, int]:
        info = parse_xdotool_shell(self._run("xdotool", "getmouselocation", "--shell"))
        return int(info.get("X", 0)), int(info.get("Y", 0))

    # --- windows ---
    def _window_props(self, handle: int) -> tuple[str, bool]:
        """(status, is_normal_app_window) from _NET_WM_STATE and _NET_WM_WINDOW_TYPE."""
        out = self._run("xprop", "-id", str(handle), "_NET_WM_STATE", "_NET_WM_WINDOW_TYPE", check=False) \
            if shutil.which("xprop") else ""
        status = "normal"
        if "_NET_WM_STATE_HIDDEN" in out:
            status = "minimized"
        elif "_NET_WM_STATE_MAXIMIZED_VERT" in out and "_NET_WM_STATE_MAXIMIZED_HORZ" in out:
            status = "maximized"
        skip_types = ("_NET_WM_WINDOW_TYPE_DOCK", "_NET_WM_WINDOW_TYPE_DESKTOP",
                      "_NET_WM_WINDOW_TYPE_SPLASH", "_NET_WM_WINDOW_TYPE_NOTIFICATION")
        return status, not any(t in out for t in skip_types)

    def list_windows(self) -> list[dict]:
        out = []
        for win in parse_wmctrl_windows(self._run("wmctrl", "-lpG"))[:60]:
            if win["desktop"] < 0 or not win["name"]:  # sticky panels/docks
                continue
            status, is_app = self._window_props(win["handle"])
            if not is_app:
                continue
            out.append({
                "name": win["name"],
                "status": status,
                "handle": win["handle"],
                "process": process_name(win["pid"]),
                "rect": win["rect"],
            })
        return out

    def foreground_window(self) -> Optional[dict]:
        try:
            handle = int(self._run("xdotool", "getactivewindow").strip())
        except (LinuxDesktopError, ValueError):
            return None
        name = self._run("xdotool", "getwindowname", str(handle), check=False).strip()
        try:
            pid = int(self._run("xdotool", "getwindowpid", str(handle), check=False).strip() or 0)
        except ValueError:
            pid = 0
        status, _ = self._window_props(handle)
        return {"name": name, "handle": handle, "process": process_name(pid), "status": status, "pid": pid}

    # --- accessibility elements ---
    def _active_frame(self, pid: int):
        Atspi = self._atspi
        desktop = Atspi.get_desktop(0)
        fallback = None
        for i in range(desktop.get_child_count()):
            app = desktop.get_child_at_index(i)
            if app is None:
                continue
            try:
                if pid and app.get_process_id() != pid:
                    continue
            except Exception:
                continue
            for j in range(app.get_child_count()):
                frame = app.get_child_at_index(j)
                if frame is None:
                    continue
                fallback = fallback or frame
                try:
                    if frame.get_state_set().contains(Atspi.StateType.ACTIVE):
                        return frame
                except Exception:
                    continue
        return fallback

    def interactive_elements(self, limit: int) -> tuple[list[dict], bool]:
        if self._atspi is None:
            return [], False
        from backend.services.desktop_service import MAX_TREE_DEPTH, TREE_WALK_TIME_BUDGET
        Atspi = self._atspi
        active = self.foreground_window() or {}
        frame = self._active_frame(active.get("pid") or 0)
        if frame is None:
            return [], False
        origin = active.get("name") or "foreground"
        deadline = time.monotonic() + TREE_WALK_TIME_BUDGET
        out: list[dict] = []
        stack = [(frame, 0)]
        while stack:
            if len(out) >= limit or time.monotonic() > deadline:
                return out, True
            node, depth = stack.pop()
            try:
                role = (node.get_role_name() or "").lower()
                states = node.get_state_set()
                showing = states.contains(Atspi.StateType.SHOWING) and states.contains(Atspi.StateType.VISIBLE)
            except Exception:
                continue
            if not showing and depth > 0:
                continue
            if depth > 0 and role in INTERACTIVE_ROLES and states.contains(Atspi.StateType.SENSITIVE):
                try:
                    ext = node.get_extents(Atspi.CoordType.SCREEN)
                    if ext.width > 1 and ext.height > 1:
                        value = ""
                        if role in TEXT_ROLES and role != "password text":
                            try:
                                count = Atspi.Text.get_character_count(node)
                                value = (Atspi.Text.get_text(node, 0, min(count, 80)) or "")[:80]
                            except Exception:
                                value = ""
                        out.append({
                            "type": role.title().replace(" ", ""),
                            "name": (node.get_name() or "").strip()[:80],
                            "value": value,
                            "x": ext.x + ext.width // 2,
                            "y": ext.y + ext.height // 2,
                            "window": origin,
                        })
                except Exception:
                    pass
            if depth < 40:
                try:
                    count = node.get_child_count()
                except Exception:
                    count = 0
                for idx in range(min(count, 500) - 1, -1, -1):  # reversed: pop() keeps reading order
                    try:
                        child = node.get_child_at_index(idx)
                    except Exception:
                        child = None
                    if child is not None:
                        stack.append((child, depth + 1))
        return out, False

    # --- input ---
    _BUTTONS = {"left": "1", "middle": "2", "right": "3"}

    def click(self, x: int, y: int, button: str, clicks: int):
        if clicks == 0:
            self._run("xdotool", "mousemove", str(x), str(y))
            return
        self._run("xdotool", "mousemove", str(x), str(y), "click", "--repeat", str(clicks),
                  "--delay", "80", self._BUTTONS[button])

    def press_keys(self, combo: str):
        self._run("xdotool", "key", "--clearmodifiers", combo)

    def type_text(self, text: str):
        self._run("xdotool", "type", "--clearmodifiers", "--delay", str(TYPE_DELAY_MS), "--", text,
                  timeout=COMMAND_TIMEOUT + len(text) * TYPE_DELAY_MS / 1000.0 * 2)

    def wheel(self, direction: str, times: int):
        button = {"up": "4", "down": "5", "left": "6", "right": "7"}[direction]
        self._run("xdotool", "click", "--repeat", str(times), "--delay", "30", button)

    def move(self, x: int, y: int):
        self._run("xdotool", "mousemove", str(x), str(y))

    def drag(self, x1: int, y1: int, x2: int, y2: int):
        self._run("xdotool", "mousemove", str(x1), str(y1), "mousedown", "1", "sleep", "0.2",
                  "mousemove", str(x2), str(y2), "sleep", "0.2", "mouseup", "1")

    def hold_ctrl(self, down: bool):
        self._run("xdotool", "keydown" if down else "keyup", "ctrl")

    # --- apps ---
    def start_apps(self) -> dict[str, str]:
        """{name: .desktop path}. Terminal=true apps (they open a terminal) are left out."""
        self._apps = scan_applications(lang=self._lang)
        return {name: info["path"] for name, info in self._apps.items() if not info["terminal"]}

    def app_program(self, desktop_path: str) -> str:
        for info in getattr(self, "_apps", {}).values():
            if info["path"] == desktop_path:
                return exec_program(info["exec"])
        return ""

    def launch(self, desktop_path: str):
        if shutil.which("gio"):
            cmd = ["gio", "launch", desktop_path]
        elif shutil.which("gtk-launch"):
            cmd = ["gtk-launch", os.path.splitext(os.path.basename(desktop_path))[0]]
        else:
            raise LinuxDesktopError("Neither 'gio' nor 'gtk-launch' is installed (package libglib2.0-bin).")
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         stdin=subprocess.DEVNULL, start_new_session=True)

    def focus_window(self, handle: int):
        self._run("wmctrl", "-i", "-a", str(handle))

    def move_window(self, handle: int, x: int, y: int, w: int, h: int):
        self._run("wmctrl", "-i", "-r", str(handle), "-e", f"0,{x},{y},{w},{h}")

    def virtual_desktop(self, operation: str) -> str:
        current, count = parse_wmctrl_desktops(self._run("wmctrl", "-d"))
        count = max(count, 1)
        if operation == "next":
            target = (current + 1) % count
            self._run("wmctrl", "-s", str(target))
            return f"switched to workspace {target + 1} of {count}"
        if operation == "previous":
            target = (current - 1) % count
            self._run("wmctrl", "-s", str(target))
            return f"switched to workspace {target + 1} of {count}"
        if operation == "create":
            self._run("wmctrl", "-n", str(count + 1))
            self._run("wmctrl", "-s", str(count), check=False)
            return f"created workspace {count + 1} (desktops with dynamic workspaces may ignore this)"
        if operation == "close":
            if count <= 1:
                raise LinuxDesktopError("There is only one workspace.")
            self._run("wmctrl", "-n", str(count - 1))
            return f"removed the last workspace ({count - 1} left)"
        raise LinuxDesktopError(f"Unknown workspace operation '{operation}'.")

    def screenshot_jpeg_b64(self) -> Optional[str]:
        from backend.routes.optics import capture_desktop_jpeg_b64
        snap = capture_desktop_jpeg_b64()
        return snap.get("image_b64") if snap.get("ok") else None
