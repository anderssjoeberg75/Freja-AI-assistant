"""Desktop GUI control for F.R.E.J.A. on Windows, via the Windows UI Automation API.

Inspired by Windows-Use (https://github.com/CursorTouch/Windows-Use, MIT): instead of a
vision model guessing pixel positions, Freja reads the accessibility tree of the foreground
window and hands the model a numbered list of interactive elements (buttons, fields, links,
list items...) with their on-screen centre. The model then acts on an element number or an
[x, y] point: click, type, scroll, move/drag, keyboard shortcuts, launch/switch/resize apps
and switch virtual desktops.

Layout:
  - Pure helpers (shortcut parsing, SendKeys escaping, fuzzy matching, Start-menu CSV
    parsing, state formatting). Platform independent and unit tested on Linux.
  - `_WindowsBackend`: the only code that touches `uiautomation` / Win32. It is imported
    lazily and only on Windows, so the backend keeps starting on other systems.
  - `DesktopController`: validation + orchestration on top of any backend object. Tests
    inject a fake backend; production uses `_WindowsBackend` on a single dedicated thread,
    because UI Automation is COM and wants all calls from one initialised thread.

Requires the optional Windows-only `uiautomation` package (see requirements.txt).
"""

from __future__ import annotations

import asyncio
import base64
import csv
import difflib
import io
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Optional

logger = logging.getLogger("freja.desktop")

# ---------------------------------------------------------------------------
# Limits
# ---------------------------------------------------------------------------
MAX_ELEMENTS = 150            # interactive elements reported per state snapshot
MAX_TREE_DEPTH = 40           # UIA tree walk depth per window
TREE_WALK_TIME_BUDGET = 4.0   # seconds; a huge window (Excel grid) must not stall Freja
MAX_TEXT_CHARS = 2000         # per type action
MAX_WAIT_SECONDS = 30
MAX_WHEEL_TIMES = 25
MAX_MULTI_TARGETS = 20
ELEMENT_CACHE_TTL = 300       # seconds an element number from desktop_state stays usable
POWERSHELL_TIMEOUT_DEFAULT = 30
POWERSHELL_TIMEOUT_MAX = 120
POWERSHELL_MAX_OUTPUT = 20000

WINDOWS_ONLY_ERROR = "Desktop control is only available when Freja runs on Windows."
UNSUPPORTED_OS_ERROR = "Desktop control is only available when Freja runs on Windows or Linux."
LINUX_ONLY_SHELL_ERROR = "run_shell runs bash and is only available when Freja runs on Linux. On Windows use run_powershell."
MISSING_UIA_ERROR = (
    "Desktop control needs the 'uiautomation' package. Install it on the Freja computer with "
    "'pip install uiautomation' (it is listed in requirements.txt) and restart Freja."
)

# UIA control types that a user can act on.
INTERACTIVE_CONTROL_TYPES = frozenset({
    "ButtonControl", "CheckBoxControl", "ComboBoxControl", "DataItemControl",
    "DocumentControl", "EditControl", "HeaderItemControl", "HyperlinkControl",
    "ListItemControl", "MenuItemControl", "RadioButtonControl", "SliderControl",
    "SpinnerControl", "SplitButtonControl", "TabItemControl", "TreeItemControl",
})

# Shortcut key aliases -> uiautomation SendKeys special key names.
KEY_ALIASES = {
    "ctrl": "Ctrl", "control": "Ctrl", "alt": "Alt", "option": "Alt", "shift": "Shift",
    "win": "Win", "windows": "Win", "command": "Win", "cmd": "Win", "super": "Win",
    "enter": "Enter", "return": "Enter", "esc": "Esc", "escape": "Esc", "tab": "Tab",
    "space": "Space", "backspace": "Back", "back": "Back", "delete": "Delete", "del": "Delete",
    "insert": "Insert", "ins": "Insert", "home": "Home", "end": "End",
    "pageup": "PageUp", "pgup": "PageUp", "pagedown": "PageDown", "pgdn": "PageDown",
    "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    "capslock": "Capital", "printscreen": "PrintScreen", "prtsc": "PrintScreen",
    "apps": "Apps", "menu": "Apps",
    **{f"f{i}": f"F{i}" for i in range(1, 13)},
}
_MODIFIERS = {"Ctrl", "Alt", "Shift", "Win"}

# Shortcuts that sign the user out, lock or power off the machine, or open the secure
# attention sequence. The agent has no reason to send them and a prompt-injected page
# should not be able to make it.
BLOCKED_SHORTCUTS = frozenset({"ctrl+alt+delete", "ctrl+alt+del", "win+l", "windows+l", "ctrl+shift+esc"})

# Command shells. run_powershell needs the user's confirmation for EVERY call; the GUI tools
# (desktop_action, run_desktop_agent - which can be "Allow always" and read untrusted screen
# text) must not offer a way around that by opening a shell or the Run dialog and typing a
# command into it.
SHELL_PROCESSES = frozenset({
    "powershell.exe", "pwsh.exe", "powershell_ise.exe", "cmd.exe", "windowsterminal.exe",
    "wt.exe", "conhost.exe", "openconsole.exe", "bash.exe", "wsl.exe", "wslhost.exe",
    "mshta.exe", "wscript.exe", "cscript.exe", "regedit.exe",
    "python.exe", "pythonw.exe", "node.exe", "mintty.exe", "forfiles.exe", "taskmgr.exe",
})
SHELL_APP_MARKERS = ("powershell", "pwsh", "terminal", "command prompt", "kommandotolken",
                     "cmd", "wsl", "ubuntu", "bash", "registry editor", "registereditorn",
                     "regedit", "conhost", "python", "node", "mintty", "forfiles",
                     "task manager", "aktivitetshanteraren", "taskmgr")
# Win+R (Run dialog) and Win+X (power-user menu with Terminal (Admin)) start commands directly.
SHELL_SHORTCUTS = frozenset({"win+r", "windows+r", "win+x", "windows+x", "ctrl+shift+esc"})
# Typed text that starts like a command line (e.g. into File Explorer's address bar, which
# runs it). Matched on the first word, case-insensitively.
_COMMAND_LINE_START = re.compile(
    r"^\s*[\"']?(?:[a-z]:\\[^\s]*\\)?(?:powershell|pwsh|cmd|wt|wsl|bash|mshta|wscript|cscript|"
    r"conhost|python|pythonw|node|mintty|forfiles|explorer|taskmgr|"
    r"rundll32|regsvr32|certutil|bitsadmin|msiexec|curl|reg|schtasks|sc|net|ftp)(?:\.exe)?(?=[\s\"'/]|$)",
    re.IGNORECASE,
)
_SHELL_LAUNCH_PHRASE = re.compile(
    r"\b(?:windows\s+powershell|command\s+prompt|kommandotolken|task\s+manager|aktivitetshanteraren)\b",
    re.IGNORECASE,
)
_LAUNCHER_PROCESSES = frozenset({"explorer.exe", "taskmgr.exe"})
_LAUNCHER_WINDOW_MARKERS = ("run", "kör", "task manager", "aktivitetshanteraren", "file explorer", "utforskaren")




def _coerce_int(value, default: int) -> int:
    """Model-chosen numbers can be null or words; fall back instead of raising (#128)."""
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return default


def _coerce_float(value, default: float) -> float:
    try:
        result = float(value)
        return result if result == result else default  # NaN
    except (TypeError, ValueError, OverflowError):
        return default

def is_shell_process(process: str) -> bool:
    return (process or "").strip().lower() in SHELL_PROCESSES


def is_shell_app_name(name: str) -> bool:
    low = (name or "").strip().lower()
    return any(re.search(r"(?<![a-z])" + re.escape(m) + r"(?![a-z])", low) for m in SHELL_APP_MARKERS)


def looks_like_command_line(text: str) -> bool:
    s = text or ""
    return bool(_COMMAND_LINE_START.match(s) or _SHELL_LAUNCH_PHRASE.search(s))


# --- Linux counterparts of the shell-escape rules above --------------------------------
# Terminal emulators, shells and interpreters. Process names come from /proc/<pid>/exe.
LINUX_SHELL_PROCESSES = frozenset({
    "gnome-terminal-server", "gnome-terminal", "kgx", "gnome-console", "ptyxis", "konsole",
    "xterm", "uxterm", "xfce4-terminal", "mate-terminal", "lxterminal", "qterminal",
    "terminator", "tilix", "alacritty", "kitty", "wezterm", "wezterm-gui", "foot", "urxvt",
    "rxvt", "st", "sakura", "guake", "tilda", "yakuake", "terminology", "cool-retro-term",
    "deepin-terminal", "blackbox", "contour", "ghostty",
    "bash", "sh", "dash", "zsh", "fish", "ksh", "tcsh", "csh",
})
# Interpreters. Not counted as shell *windows* (many Linux GUI apps run on python3, and a REPL
# always sits inside a terminal window, which is blocked), but a menu entry whose Exec line
# starts one runs arbitrary code, so launch_app refuses those.
LINUX_INTERPRETERS = frozenset({"python", "python2", "python3", "node", "nodejs", "perl", "ruby",
                                "lua", "php", "tclsh", "wish", "gjs", "osascript"})


def linux_program_is_shell(program: str) -> bool:
    """True for a terminal, shell or interpreter program name (python3.12 -> python3)."""
    name = (program or "").strip().lower()
    base = re.sub(r"[0-9.]+$", "", name)
    return (name in LINUX_SHELL_PROCESSES or name in LINUX_INTERPRETERS
            or base in LINUX_INTERPRETERS or base in LINUX_SHELL_PROCESSES)
LINUX_SHELL_APP_MARKERS = ("terminal", "konsole", "xterm", "console", "bash", "zsh", "shell",
                           "kitty", "alacritty", "tilix", "terminator", "guake",
                           "yakuake", "tilda", "wezterm", "foot", "ptyxis", "ghostty",
                           "kör kommando", "run command", "uxterm", "urxvt")
# Ctrl+Alt+T opens a terminal (Ubuntu, Mint, KDE); Alt+F2 opens a run-a-command dialog
# (GNOME, KDE KRunner, Xfce); Super+R and Super+Enter open a terminal/launcher in tiling setups.
LINUX_SHELL_SHORTCUTS = frozenset({
    "ctrl+alt+t", "alt+f2", "alt+space", "super+r", "super+enter", "super+return",
    "super+t", "ctrl+alt+enter",
})
# Lock, log out, kill the X server, switch to a text console (a login prompt), magic SysRq.
LINUX_BLOCKED_SHORTCUTS = frozenset({
    "ctrl+alt+delete", "ctrl+alt+del", "super+l", "ctrl+alt+l", "ctrl+alt+backspace",
    "ctrl+alt+end", "ctrl+alt+insert", "super+escape",
    *{f"ctrl+alt+f{i}" for i in range(1, 13)},
})
# Launchers and file managers: typing a command or a script path there and pressing Enter
# runs it (GNOME's Alt+F2 dialog belongs to gnome-shell, KDE's to krunner/plasmashell).
LINUX_LAUNCHER_PROCESSES = frozenset({
    "gnome-shell", "krunner", "plasmashell", "xfce4-appfinder", "rofi", "dmenu", "wofi",
    "ulauncher", "albert", "synapse", "kupfer", "nautilus", "dolphin", "thunar", "nemo",
    "caja", "pcmanfm", "pcmanfm-qt", "spacefm", "krusader",
})
_LINUX_COMMAND_LINE_START = re.compile(
    r"^\s*[\"']?(?:[~./][^\s]*/)?(?:sudo|su|pkexec|doas|bash|sh|dash|zsh|fish|ksh|csh|tcsh|"
    r"nohup|setsid|xterm|gnome-terminal|konsole|kgx|xfce4-terminal|alacritty|kitty|"
    r"python[0-9.]*|perl|ruby|node|php|lua|curl|wget|nc|ncat|netcat|socat|ssh|scp|rm|dd|mkfs[.a-z0-9]*|"
    r"chmod|chown|crontab|systemctl|apt|apt-get|dpkg|snap|flatpak|pip[0-9.]*|"
    r"xdg-open|gio|gtk-launch|busybox|xargs|pkill|killall|"
    r"shutdown|reboot|poweroff|passwd|useradd|usermod|visudo|iptables|nft)"
    r"(?=[\s\"';|&<>]|$)"
    r"|^\s*(?:\./|~/|/)[^\s]*\.(?:sh|bash|run|appimage|py|pl|rb|desktop)(?:\s|$)",
    re.IGNORECASE,
)
# A command smuggled into longer text: $(...), a pipe into a shell or interpreter, &&, or a #! line.
_LINUX_SHELL_SYNTAX = re.compile(r"(\$\(|\|\s*(?:sh|bash|zsh|dash|python[0-9.]*|perl)\b|&&|^#!)", re.MULTILINE)
_LINUX_SHELL_LAUNCH_PHRASE = re.compile(r"\b(?:terminal|konsole|xterm|run\s+command|kör\s+kommando)\b",
                                        re.IGNORECASE)


def linux_looks_like_command_line(text: str) -> bool:
    s = text or ""
    return bool(_LINUX_COMMAND_LINE_START.match(s) or _LINUX_SHELL_SYNTAX.search(s)
                or _LINUX_SHELL_LAUNCH_PHRASE.search(s))


def _combo_matches(shortcut: str, blocked: frozenset) -> bool:
    parts = set(normalize_shortcut(shortcut).split("+"))
    aliases = {"win": "super", "windows": "super", "meta": "super", "cmd": "super", "command": "super",
               "control": "ctrl", "del": "delete", "return": "enter", "esc": "escape"}
    parts = {aliases.get(p, p) for p in parts}
    return any({aliases.get(p, p) for p in b.split("+")} == parts for b in blocked)


class PlatformProfile:
    """The OS-specific half of desktop control's safety rules and wording."""

    def __init__(self, name, shell_tool, app_menu, shell_processes, shell_app_markers,
                 shell_shortcuts, blocked_shortcuts, launcher_processes, command_line_check):
        self.name = name
        self.shell_tool = shell_tool
        self.app_menu = app_menu
        self.shell_processes = shell_processes
        self.shell_app_markers = shell_app_markers
        self.shell_shortcuts = shell_shortcuts
        self.blocked_shortcuts = blocked_shortcuts
        self.launcher_processes = launcher_processes
        self.command_line_check = command_line_check

    def is_shell_process(self, process: str) -> bool:
        return (process or "").strip().lower() in self.shell_processes

    def is_shell_app_name(self, name: str) -> bool:
        low = (name or "").strip().lower()
        return any(re.search(r"(?<![a-z])" + re.escape(m) + r"(?![a-z])", low) for m in self.shell_app_markers)

    def is_blocked_shortcut(self, shortcut: str) -> bool:
        if self.name == "windows":
            return is_blocked_shortcut(shortcut)
        parts = set(normalize_shortcut(shortcut).split("+"))
        if parts & {"sysrq"} or ("alt" in parts and parts & {"printscreen", "prtsc"}):
            return True
        if {"ctrl", "alt"} <= parts and parts & {"delete", "del"}:
            return True
        return _combo_matches(shortcut, self.blocked_shortcuts)

    def is_shell_shortcut(self, shortcut: str) -> bool:
        if self.name == "windows":
            return normalize_shortcut(shortcut) in self.shell_shortcuts
        return _combo_matches(shortcut, self.shell_shortcuts)

    def looks_like_command_line(self, text: str) -> bool:
        return self.command_line_check(text)


WINDOWS_PROFILE = PlatformProfile(
    "windows", "run_powershell", "Start menu", SHELL_PROCESSES, SHELL_APP_MARKERS,
    SHELL_SHORTCUTS, BLOCKED_SHORTCUTS, _LAUNCHER_PROCESSES, looks_like_command_line,
)
LINUX_PROFILE = PlatformProfile(
    "linux", "run_shell", "application menu", LINUX_SHELL_PROCESSES, LINUX_SHELL_APP_MARKERS,
    LINUX_SHELL_SHORTCUTS, LINUX_BLOCKED_SHORTCUTS, LINUX_LAUNCHER_PROCESSES,
    linux_looks_like_command_line,
)

# Virtual desktop operations through the built-in Windows shortcuts (no COM needed).
VIRTUAL_DESKTOP_SHORTCUTS = {
    "create": "win+ctrl+d",
    "next": "win+ctrl+right",
    "previous": "win+ctrl+left",
    "close": "win+ctrl+f4",
}


class DesktopError(Exception):
    """A user-facing desktop control failure (bad input, stale element, platform)."""


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------
def shortcut_to_sendkeys(shortcut: str) -> str:
    """'ctrl+shift+n' -> '{Ctrl}{Shift}n'. Raises DesktopError on an unknown key."""
    raw = (shortcut or "").strip()
    if not raw:
        raise DesktopError("The shortcut is empty.")
    # A literal '+' key is written 'plus'.
    parts = [p.strip() for p in raw.split("+")]
    if any(not p for p in parts):
        raise DesktopError(f"Invalid shortcut '{shortcut}'. Combine keys with '+', e.g. 'ctrl+c'.")
    out = []
    for part in parts:
        low = part.lower()
        if low == "plus":
            out.append("{+}")
        elif len(part) == 1:
            out.append(escape_text_for_sendkeys(part.lower()))
        elif low in KEY_ALIASES:
            out.append("{" + KEY_ALIASES[low] + "}")
        else:
            raise DesktopError(f"Unknown key '{part}' in shortcut '{shortcut}'.")
    return "".join(out)


def normalize_shortcut(shortcut: str) -> str:
    return "+".join(p.strip().lower() for p in (shortcut or "").split("+"))


def is_blocked_shortcut(shortcut: str) -> bool:
    parts = set(normalize_shortcut(shortcut).split("+"))
    if {"ctrl", "alt"} <= parts and parts & {"delete", "del"}:
        return True
    return any(set(blocked.split("+")) == parts for blocked in BLOCKED_SHORTCUTS)


def escape_text_for_sendkeys(text: str) -> str:
    """Escapes text so uiautomation.SendKeys types it literally."""
    out = []
    for ch in text:
        if ch == "{":
            out.append("{{}")
        elif ch == "}":
            out.append("{}}")
        elif ch == "\n":
            out.append("{Enter}")
        elif ch == "\t":
            out.append("{Tab}")
        elif ch == "\r":
            continue
        else:
            out.append(ch)
    return "".join(out)


def best_match(query: str, candidates: list[str], cutoff: float = 0.55) -> Optional[str]:
    """Case-insensitive fuzzy match: exact > prefix/substring > difflib ratio."""
    q = (query or "").strip().lower()
    if not q or not candidates:
        return None
    lowered = {c.lower(): c for c in candidates if c}
    if q in lowered:
        return lowered[q]
    substring_hits = [c for low, c in lowered.items() if q in low]
    if substring_hits:
        return min(substring_hits, key=len)
    hits = difflib.get_close_matches(q, list(lowered.keys()), n=1, cutoff=cutoff)
    return lowered[hits[0]] if hits else None


def parse_start_apps_csv(text: str) -> dict[str, str]:
    """Parses `Get-StartApps | ConvertTo-Csv` output into {name: AppID}."""
    apps = {}
    try:
        for row in csv.DictReader(io.StringIO((text or "").strip())):
            name, app_id = (row.get("Name") or "").strip(), (row.get("AppID") or "").strip()
            if name and app_id:
                apps[name] = app_id
    except csv.Error as exc:
        logger.warning("[DESKTOP] Could not parse Start menu app list: %s", exc)
    return apps


def parse_point(value: Any, name: str = "loc") -> tuple[int, int]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise DesktopError(f"'{name}' must be [x, y].")
    try:
        x, y = int(round(float(value[0]))), int(round(float(value[1])))
    except (TypeError, ValueError):
        raise DesktopError(f"'{name}' must contain two numbers.")
    return x, y


def format_desktop_state(state: dict) -> str:
    """Compact text rendering of a state snapshot for an LLM prompt."""
    lines = []
    if state.get("platform"):
        os_name = {"linux": "Linux (keys: 'super' is the Windows/Super key)", "windows": "Windows"}
        lines.append(f"Operating system: {os_name.get(state['platform'], state['platform'])}")
    active = state.get("active_window") or {}
    lines.append(f"Active window: {active.get('name') or '(desktop)'}"
                 + (f" [{active.get('process')}]" if active.get("process") else ""))
    wins = state.get("windows") or []
    if wins:
        lines.append("Open windows:")
        for w in wins:
            lines.append(f"  - {w.get('name')} ({w.get('status')})")
    lines.append(f"Cursor: {state.get('cursor')}  Screen: {state.get('screen')}")
    elements = state.get("elements") or []
    lines.append("Interactive elements (number | type | name | value | centre x,y):")
    if not elements:
        lines.append("  (none found)")
    for el in elements:
        value = f" | value={el['value']}" if el.get("value") else ""
        lines.append(f"  [{el['id']}] {el['type']} | {el.get('name') or '-'}{value} | {el['x']},{el['y']}")
    if state.get("truncated"):
        lines.append("  (list truncated)")
    if state.get("elements_note"):
        lines.append(f"Note: {state['elements_note']}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Windows backend (lazy, Windows only)
# ---------------------------------------------------------------------------
class _WindowsBackend:
    """All uiautomation / Win32 calls. Every method runs on the controller's UIA thread."""

    def __init__(self):
        import uiautomation as uia  # noqa: WPS433 - optional, Windows only
        self.uia = uia
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # coordinates in physical pixels
        except Exception:
            pass

    platform = "windows"

    def platform_name(self) -> str:
        return "windows"

    # --- screen / cursor ---
    def screen_bounds(self) -> tuple[int, int, int, int]:
        import ctypes
        gsm = ctypes.windll.user32.GetSystemMetrics
        left, top, width, height = gsm(76), gsm(77), gsm(78), gsm(79)  # virtual screen
        if width <= 0 or height <= 0:
            w, h = self.uia.GetScreenSize()
            return 0, 0, w, h
        return left, top, width, height

    def cursor(self) -> tuple[int, int]:
        return tuple(self.uia.GetCursorPos())

    # --- windows ---
    def _window_status(self, control) -> str:
        handle = control.NativeWindowHandle
        if handle and self.uia.IsIconic(handle):
            return "minimized"
        if handle and self.uia.IsZoomed(handle):
            return "maximized"
        return "normal"

    def _process_name(self, pid: int) -> str:
        try:
            import psutil
            return psutil.Process(pid).name()
        except Exception:
            return ""

    def list_windows(self) -> list[dict]:
        out = []
        for child in self.uia.GetRootControl().GetChildren():
            try:
                if child.ControlTypeName not in ("WindowControl", "PaneControl"):
                    continue
                if child.ClassName in ("Progman", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
                    continue
                if not child.Name:
                    continue
                pattern = child.GetPattern(self.uia.PatternId.WindowPattern)
                if pattern is None or not (pattern.CanMinimize or pattern.CanMaximize):
                    continue
                status = self._window_status(child)
                rect = child.BoundingRectangle
                if rect.isempty() and status != "minimized":
                    continue
                out.append({
                    "name": child.Name,
                    "status": status,
                    "handle": child.NativeWindowHandle,
                    "process": self._process_name(child.ProcessId),
                    "rect": [rect.left, rect.top, rect.width(), rect.height()],
                })
            except Exception as exc:  # windows close while we look at them
                logger.debug("[DESKTOP] Skipping window during enumeration: %s", exc)
        return out

    def foreground_window(self) -> Optional[dict]:
        control = self.uia.GetForegroundControl()
        if control is None:
            return None
        top = control.GetTopLevelControl() or control
        if top.ClassName == "Progman":
            return None
        return {
            "name": top.Name,
            "handle": top.NativeWindowHandle,
            "process": self._process_name(top.ProcessId),
            "status": self._window_status(top),
        }

    def _walk(self, root, origin: str, deadline: float, out: list, limit: int):
        for control, _depth in self.uia.WalkControl(root, includeTop=False, maxDepth=MAX_TREE_DEPTH):
            if len(out) >= limit or time.monotonic() > deadline:
                return True
            try:
                ctype = control.ControlTypeName
                if ctype not in INTERACTIVE_CONTROL_TYPES:
                    continue
                if control.IsOffscreen or not control.IsEnabled:
                    continue
                rect = control.BoundingRectangle
                if rect.width() <= 1 or rect.height() <= 1:
                    continue
                name = (control.Name or "").strip()
                value = ""
                if ctype in ("EditControl", "ComboBoxControl"):
                    try:
                        pattern = control.GetPattern(self.uia.PatternId.ValuePattern)
                        if pattern is not None and not getattr(control, "IsPassword", False):
                            value = (pattern.Value or "")[:80]
                    except Exception:
                        value = ""
                out.append({
                    "type": ctype.replace("Control", ""),
                    "name": name[:80],
                    "value": value,
                    "x": rect.xcenter(),
                    "y": rect.ycenter(),
                    "window": origin,
                })
            except Exception:
                continue
        return False

    def interactive_elements(self, limit: int) -> tuple[list[dict], bool]:
        """Elements of the foreground window first, then the taskbar."""
        out: list[dict] = []
        deadline = time.monotonic() + TREE_WALK_TIME_BUDGET
        truncated = False
        fg = self.uia.GetForegroundControl()
        if fg is not None:
            top = fg.GetTopLevelControl() or fg
            truncated = self._walk(top, top.Name or "foreground", deadline, out, limit)
        if not truncated:
            taskbar = self.uia.PaneControl(searchDepth=1, ClassName="Shell_TrayWnd")
            if taskbar.Exists(0, 0):
                truncated = self._walk(taskbar, "Taskbar", deadline, out, limit)
        return out, truncated

    # --- input ---
    def click(self, x: int, y: int, button: str, clicks: int):
        if clicks == 0:
            self.uia.SetCursorPos(x, y)
            return
        fn = {"left": self.uia.Click, "right": self.uia.RightClick, "middle": self.uia.MiddleClick}[button]
        for _ in range(clicks):
            fn(x, y, waitTime=0.05)

    def send_keys(self, keys: str):
        self.uia.SendKeys(keys, interval=0.01, waitTime=0.05)

    def wheel(self, direction: str, times: int):
        if direction == "up":
            self.uia.WheelUp(times)
        elif direction == "down":
            self.uia.WheelDown(times)
        else:  # horizontal scrolling = Shift + wheel in nearly every Windows app
            self.uia.PressKey(self.uia.Keys.VK_SHIFT, waitTime=0.02)
            try:
                (self.uia.WheelUp if direction == "left" else self.uia.WheelDown)(times)
            finally:
                self.uia.ReleaseKey(self.uia.Keys.VK_SHIFT, waitTime=0.02)

    def move(self, x: int, y: int):
        self.uia.MoveTo(x, y, moveSpeed=5)

    def drag(self, x1: int, y1: int, x2: int, y2: int):
        self.uia.DragDrop(x1, y1, x2, y2, moveSpeed=2)

    def hold_ctrl(self, down: bool):
        (self.uia.PressKey if down else self.uia.ReleaseKey)(self.uia.Keys.VK_CONTROL, waitTime=0.05)

    # --- apps ---
    def start_apps(self) -> dict[str, str]:
        out, code = run_powershell_sync("Get-StartApps | ConvertTo-Csv -NoTypeInformation", 20)
        if code != 0:
            logger.warning("[DESKTOP] Get-StartApps failed (exit %s): %s", code, out[:200])
            return {}
        return parse_start_apps_csv(out)

    def launch(self, app_id: str):
        if os.path.isabs(app_id) and os.path.exists(app_id):
            os.startfile(app_id)  # noqa: S606 - a Start-menu entry path, not model text
        else:
            os.startfile(f"shell:AppsFolder\\{app_id}")

    def focus_window(self, handle: int):
        if self.uia.IsIconic(handle):
            self.uia.ShowWindow(handle, self.uia.SW.Restore)
        # SetForegroundWindow alone is refused when Freja's own process is not in the
        # foreground (Windows' foreground lock); SwitchToThisWindow is not subject to it.
        self.uia.SwitchToThisWindow(handle)
        self.uia.SetForegroundWindow(handle)

    def move_window(self, handle: int, x: int, y: int, w: int, h: int):
        self.uia.ControlFromHandle(handle).MoveWindow(x, y, w, h)

    def screenshot_jpeg_b64(self) -> Optional[str]:
        from backend.routes.optics import capture_desktop_jpeg_b64
        snap = capture_desktop_jpeg_b64()
        return snap.get("image_b64") if snap.get("ok") else None


# ---------------------------------------------------------------------------
# PowerShell
# ---------------------------------------------------------------------------
def run_powershell_sync(command: str, timeout: int) -> tuple[str, int]:
    """Runs one PowerShell command (UTF-8 output) in the user's home directory."""
    if os.name != "nt":
        return WINDOWS_ONLY_ERROR, 1
    script = "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; " + command
    encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
            capture_output=True, timeout=timeout, cwd=os.path.expanduser("~"),
        )
    except subprocess.TimeoutExpired:
        return f"The command did not finish within {timeout} seconds and was stopped.", 1
    except Exception as exc:
        return f"Could not run PowerShell: {type(exc).__name__}: {exc}", 1
    stdout = result.stdout.decode("utf-8", errors="replace") if result.stdout else ""
    stderr = result.stderr.decode("utf-8", errors="replace") if result.stderr else ""
    return (stdout or stderr), result.returncode


async def run_powershell(command: str, timeout: int = POWERSHELL_TIMEOUT_DEFAULT) -> dict:
    command = (command or "").strip()
    if not command:
        return {"error": "The 'command' parameter is required."}
    timeout = max(1, min(POWERSHELL_TIMEOUT_MAX, int(timeout or POWERSHELL_TIMEOUT_DEFAULT)))
    if os.name != "nt":
        return {"error": WINDOWS_ONLY_ERROR}
    logger.info("[DESKTOP] Running PowerShell command (timeout %ss): %s", timeout, command[:200])
    output, code = await asyncio.to_thread(run_powershell_sync, command, timeout)
    try:
        from backend.services.codex_service import redact_secrets
        output = redact_secrets(output)
    except Exception:
        pass
    truncated = len(output) > POWERSHELL_MAX_OUTPUT
    logger.info("[DESKTOP] PowerShell finished with exit code %s (%d chars output).", code, len(output))
    return {
        "status": "success" if code == 0 else "error",
        "exit_code": code,
        "output": output[:POWERSHELL_MAX_OUTPUT] + ("\n[output truncated]" if truncated else ""),
    }


# ---------------------------------------------------------------------------
# Linux shell (bash) - the counterpart of run_powershell
# ---------------------------------------------------------------------------
SHELL_TIMEOUT_DEFAULT = POWERSHELL_TIMEOUT_DEFAULT
SHELL_TIMEOUT_MAX = POWERSHELL_TIMEOUT_MAX


def run_shell_sync(command: str, timeout: int) -> tuple[str, int]:
    """Runs one bash command in the user's home directory, without login/rc files, in its
    own process group so a timeout stops everything it started."""
    if not sys.platform.startswith("linux"):
        return LINUX_ONLY_SHELL_ERROR, 1
    bash = shutil.which("bash") or "/bin/bash"
    env = dict(os.environ, LC_ALL=os.environ.get("LC_ALL") or "C.UTF-8")
    try:
        proc = subprocess.Popen(
            [bash, "--noprofile", "--norc", "-c", command],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            cwd=os.path.expanduser("~"), env=env, start_new_session=True,
        )
    except Exception as exc:
        return f"Could not run bash: {type(exc).__name__}: {exc}", 1
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, AttributeError):
            proc.kill()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except OSError:
                pass
        return f"The command did not finish within {timeout} seconds and was stopped.", 1
    return (out or b"").decode("utf-8", errors="replace"), proc.returncode


async def run_shell(command: str, timeout: int = SHELL_TIMEOUT_DEFAULT) -> dict:
    command = (command or "").strip()
    if not command:
        return {"error": "The 'command' parameter is required."}
    timeout = max(1, min(SHELL_TIMEOUT_MAX, _coerce_int(timeout, SHELL_TIMEOUT_DEFAULT) or SHELL_TIMEOUT_DEFAULT))
    if not sys.platform.startswith("linux"):
        return {"error": LINUX_ONLY_SHELL_ERROR}
    logger.info("[DESKTOP] Running bash command (timeout %ss): %s", timeout, command[:200])
    output, code = await asyncio.to_thread(run_shell_sync, command, timeout)
    try:
        from backend.services.codex_service import redact_secrets
        output = redact_secrets(output)
    except Exception:
        pass
    truncated = len(output) > POWERSHELL_MAX_OUTPUT
    logger.info("[DESKTOP] bash finished with exit code %s (%d chars output).", code, len(output))
    return {
        "status": "success" if code == 0 else "error",
        "exit_code": code,
        "output": output[:POWERSHELL_MAX_OUTPUT] + ("\n[output truncated]" if truncated else ""),
    }


# ---------------------------------------------------------------------------
# Controller
# ---------------------------------------------------------------------------
class DesktopController:
    """Validates actions and drives a backend. All backend calls go through `_call`."""

    def __init__(self, backend_factory: Optional[Callable[[], Any]] = None, run_inline: bool = False):
        self._backend_factory = backend_factory
        self._backend = None
        self._run_inline = run_inline
        self._executor: Optional[ThreadPoolExecutor] = None
        self._lock = asyncio.Lock()
        self._elements: list[dict] = []
        self._elements_at = 0.0
        self._init_lock = threading.Lock()
        self._typed_buffer = ""
        self._profile_cache: Optional[PlatformProfile] = None

    # --- backend plumbing ---
    def _uia_thread_init(self):
        try:
            import uiautomation as uia
            threading.current_thread()._freja_uia_init = uia.UIAutomationInitializerInThread()
        except Exception as exc:
            logger.debug("[DESKTOP] UIA thread init skipped: %s", exc)

    def _make_backend(self):
        if self._backend_factory is not None:
            return self._backend_factory()
        if sys.platform.startswith("linux"):
            from backend.services.desktop_linux import LinuxBackend, LinuxDesktopError
            try:
                return LinuxBackend()
            except LinuxDesktopError as exc:
                raise DesktopError(str(exc))
        if os.name != "nt":
            raise DesktopError(UNSUPPORTED_OS_ERROR)
        try:
            return _WindowsBackend()
        except ImportError:
            raise DesktopError(MISSING_UIA_ERROR)

    def _get_backend(self):
        with self._init_lock:
            if self._backend is None:
                self._backend = self._make_backend()
                logger.info("[DESKTOP] Desktop control backend ready (%s).", type(self._backend).__name__)
            return self._backend

    async def _call(self, fn_name: str, *args):
        def _run():
            try:
                return getattr(self._get_backend(), fn_name)(*args)
            except DesktopError:
                raise
            except Exception as exc:
                # The Linux backend reports missing tools/sessions with its own exception type.
                if type(exc).__name__ == "LinuxDesktopError":
                    raise DesktopError(str(exc))
                raise
        if self._run_inline:
            return _run()
        if self._executor is None:
            self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="freja-uia",
                                                initializer=self._uia_thread_init)
        return await asyncio.get_running_loop().run_in_executor(self._executor, _run)

    async def _profile(self) -> PlatformProfile:
        """Safety rules for the backend's OS. Backends say which OS they drive; anything that
        does not (test doubles of the Windows backend) gets the Windows rules."""
        if self._profile_cache is None:
            backend = await self._ensure_backend()
            name = getattr(backend, "platform", None)
            self._profile_cache = LINUX_PROFILE if name == "linux" else WINDOWS_PROFILE
        return self._profile_cache

    async def _ensure_backend(self):
        """Creates the backend on the desktop thread (UI Automation must live there)."""
        if self._run_inline:
            return self._get_backend()
        if self._executor is None:
            self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="freja-uia",
                                                initializer=self._uia_thread_init)
        try:
            return await asyncio.get_running_loop().run_in_executor(self._executor, self._get_backend)
        except Exception as exc:
            if type(exc).__name__ == "LinuxDesktopError":
                raise DesktopError(str(exc))
            raise

    async def _press(self, shortcut: str):
        """Presses one key combination given as 'ctrl+a' / 'enter'."""
        if (await self._profile()).name == "linux":
            from backend.services.desktop_linux import shortcut_to_xdotool
            await self._call("press_keys", shortcut_to_xdotool(shortcut))
        else:
            await self._call("send_keys", shortcut_to_sendkeys(shortcut))

    async def _type_literal(self, text: str):
        if (await self._profile()).name == "linux":
            await self._call("type_text", text)
        else:
            await self._call("send_keys", escape_text_for_sendkeys(text))

    async def _clear_field(self):
        if (await self._profile()).name == "linux":
            await self._press("ctrl+a")
            await self._press("backspace")
        else:
            await self._call("send_keys", "{Ctrl}a{Back}")

    # --- validation ---
    async def _refuse_in_shell(self, action: str):
        """Keyboard input into a console window would run commands without run_powershell's
        per-call confirmation."""
        profile = await self._profile()
        active = await self._call("foreground_window") or {}
        if profile.is_shell_process(active.get("process")):
            raise DesktopError(f"'{action}' is blocked while a command shell ({active.get('process')}) "
                               f"is the active window. Use {profile.shell_tool}, which asks the user first.")

    async def _check_point(self, x: int, y: int):
        left, top, width, height = await self._call("screen_bounds")
        if not (left <= x < left + width and top <= y < top + height):
            raise DesktopError(f"Point ({x},{y}) is outside the screen ({left},{top} {width}x{height}).")

    def _element(self, number: Any) -> dict:
        try:
            idx = int(number)
        except (TypeError, ValueError):
            raise DesktopError("'element' must be an element number from desktop_state.")
        if not self._elements or time.time() - self._elements_at > ELEMENT_CACHE_TTL:
            raise DesktopError("No recent desktop state. Call desktop_state first, then use its element numbers.")
        for el in self._elements:
            if el["id"] == idx:
                return el
        raise DesktopError(f"Element {idx} is not in the latest desktop state (1-{len(self._elements)}).")

    async def _target(self, args: dict, point_key: str = "loc") -> tuple[int, int, str]:
        """Resolves `element` (number) or `loc` ([x, y]) to a checked screen point."""
        if args.get("element") is not None:
            el = self._element(args["element"])
            x, y, label = el["x"], el["y"], f"element {el['id']} ({el['type']} '{el.get('name') or '-'}')"
        elif args.get(point_key) is not None:
            x, y = parse_point(args[point_key], point_key)
            label = f"({x},{y})"
        else:
            raise DesktopError(f"Give either 'element' (number from desktop_state) or '{point_key}' ([x, y]).")
        await self._check_point(x, y)
        return x, y, label

    # --- state ---
    async def get_state(self, include_screenshot: bool = False) -> dict:
        async with self._lock:
            started = time.monotonic()
            windows = await self._call("list_windows")
            active = await self._call("foreground_window")
            elements, truncated = await self._call("interactive_elements", MAX_ELEMENTS)
            for i, el in enumerate(elements, start=1):
                el["id"] = i
            self._elements, self._elements_at = elements, time.time()
            left, top, width, height = await self._call("screen_bounds")
            state = {
                "ok": True,
                "active_window": active,
                "windows": [{k: w[k] for k in ("name", "status", "process") if k in w} for w in windows],
                "cursor": list(await self._call("cursor")),
                "screen": [left, top, width, height],
                "elements": elements,
                "truncated": truncated,
            }
            note = getattr(self._get_backend(), "elements_unavailable_reason", None)
            if isinstance(note, str) and note:
                state["elements_note"] = note
            state["platform"] = (await self._profile()).name
            if include_screenshot:
                image = await self._call("screenshot_jpeg_b64")
                if image:
                    state["attach_image"] = {"mimeType": "image/jpeg", "data": image}
            logger.info("[DESKTOP] State captured: %d windows, %d elements, active=%r (%.2fs).",
                        len(windows), len(elements), (active or {}).get("name"), time.monotonic() - started)
            return state

    # --- actions ---
    async def perform(self, action: str, args: dict) -> dict:
        action = (action or "").strip().lower()
        handler = getattr(self, f"_do_{action}", None)
        if handler is None:
            return {"error": f"Unknown desktop action '{action}'."}
        try:
            async with self._lock:
                message = await handler(args or {})
            logger.info("[DESKTOP] %s: %s", action, message)
            return {"status": "success", "action": action, "message": message}
        except DesktopError as exc:
            logger.warning("[DESKTOP] %s refused: %s", action, exc)
            return {"error": str(exc)}
        except Exception as exc:
            logger.exception("[DESKTOP] %s failed", action)
            return {"error": f"Desktop action '{action}' failed: {type(exc).__name__}: {exc}"}

    async def _do_click(self, args):
        button = str(args.get("button") or "left").lower()
        if button not in ("left", "right", "middle"):
            raise DesktopError("'button' must be left, right or middle.")
        clicks = _coerce_int(args.get("clicks"), 1)
        if clicks not in (0, 1, 2):
            raise DesktopError("'clicks' must be 0 (hover), 1 or 2.")
        x, y, label = await self._target(args)
        await self._call("click", x, y, button, clicks)
        kind = {0: "Hovered over", 1: f"{button.title()}-clicked", 2: f"Double {button}-clicked"}[clicks]
        return f"{kind} {label}."

    async def _is_launcher_window(self) -> bool:
        profile = await self._profile()
        active = await self._call("foreground_window") or {}
        proc = (active.get("process") or "").strip().lower()
        if profile.name == "linux":
            return proc in profile.launcher_processes
        win = (active.get("name") or active.get("window") or "").strip().lower()
        if proc in _LAUNCHER_PROCESSES:
            return True
        return any(m in win for m in _LAUNCHER_WINDOW_MARKERS)

    @staticmethod
    def _launcher_words(profile: PlatformProfile) -> str:
        return ("a launcher, run dialog or file manager" if profile.name == "linux"
                else "Explorer, Run or Task Manager")

    async def _do_type(self, args):
        text = args.get("text")
        if not isinstance(text, str) or text == "":
            raise DesktopError("'text' is required for type.")
        if len(text) > MAX_TEXT_CHARS:
            raise DesktopError(f"'text' is longer than {MAX_TEXT_CHARS} characters.")
        has_target = args.get("element") is not None or args.get("loc") is not None
        if has_target or args.get("clear"):
            self._typed_buffer = ""
        candidate_buffer = (self._typed_buffer + text)[-500:]
        profile = await self._profile()
        if profile.looks_like_command_line(text) or profile.looks_like_command_line(candidate_buffer):
            raise DesktopError("Typing a command line is blocked in desktop control. "
                               f"Use {profile.shell_tool}, which asks the user first.")
        # Line breaks in `text` send Enter/Return (SendKeys maps \n -> {Enter}; xdotool types Return),
        # so they must trigger the same launcher guard as `press_enter=True` (#181).
        has_enter = bool(args.get("press_enter")) or ("\n" in text) or ("\r" in text)
        if has_enter and await self._is_launcher_window():
            raise DesktopError(f"Pressing Enter after typing into {self._launcher_words(profile)} is blocked. "
                               f"Use {profile.shell_tool}, which asks the user first.")
        label = "the focused field"
        await self._refuse_in_shell("type")
        if has_target:
            x, y, label = await self._target(args)
            await self._call("click", x, y, "left", 1)
            # The click may have focused a console window or launcher/Explorer (#181).
            await self._refuse_in_shell("type")
            if has_enter and await self._is_launcher_window():
                raise DesktopError(f"Pressing Enter after typing into {self._launcher_words(profile)} is blocked. "
                                   f"Use {profile.shell_tool}, which asks the user first.")
        caret = str(args.get("caret_position") or "idle").lower()
        if caret == "start":
            await self._press("home")
        elif caret == "end":
            await self._press("end")
        if args.get("clear"):
            await self._clear_field()
        await self._type_literal(text)
        self._typed_buffer = "" if has_enter else candidate_buffer
        if args.get("press_enter"):
            await self._press("enter")
        return f"Typed {len(text)} characters into {label}" + (" and pressed Enter." if args.get("press_enter") else ".")

    async def _do_scroll(self, args):
        direction = str(args.get("direction") or "down").lower()
        if direction not in ("up", "down", "left", "right"):
            raise DesktopError("'direction' must be up, down, left or right.")
        times = max(1, min(MAX_WHEEL_TIMES, _coerce_int(args.get("wheel_times"), 3) or 3))
        label = "the cursor position"
        if args.get("element") is not None or args.get("loc") is not None:
            x, y, label = await self._target(args)
            await self._call("move", x, y)
        await self._call("wheel", direction, times)
        return f"Scrolled {direction} {times} notches at {label}."

    async def _do_move(self, args):
        x, y, label = await self._target(args)
        await self._call("move", x, y)
        return f"Moved the mouse to {label}."

    async def _do_drag(self, args):
        if args.get("from_loc") is not None:
            x1, y1 = parse_point(args["from_loc"], "from_loc")
            await self._check_point(x1, y1)
        else:
            x1, y1 = await self._call("cursor")
        x2, y2, label = await self._target(args)
        await self._call("drag", x1, y1, x2, y2)
        return f"Dragged from ({x1},{y1}) to {label}."

    async def _do_shortcut(self, args):
        shortcut = str(args.get("shortcut") or args.get("text") or "").strip()
        profile = await self._profile()
        if profile.is_blocked_shortcut(shortcut):
            raise DesktopError(f"The shortcut '{shortcut}' is blocked (it locks, signs out or opens the security screen).")
        norm = normalize_shortcut(shortcut)
        if profile.is_shell_shortcut(shortcut):
            raise DesktopError(f"The shortcut '{shortcut}' is blocked (it opens a command prompt). "
                               f"Use {profile.shell_tool}, which asks the user first.")
        if norm in ("enter", "return") and self._typed_buffer and await self._is_launcher_window():
            raise DesktopError(f"Pressing Enter after typing into {self._launcher_words(profile)} is blocked. "
                               f"Use {profile.shell_tool}, which asks the user first.")
        await self._refuse_in_shell("shortcut")
        try:
            await self._press(shortcut)
        except Exception as exc:
            if type(exc).__name__ == "LinuxDesktopError":
                raise DesktopError(str(exc))
            raise
        if norm in ("enter", "return"):
            self._typed_buffer = ""
        return f"Pressed {norm}."

    async def _do_wait(self, args):
        seconds = max(0.0, min(float(MAX_WAIT_SECONDS), _coerce_float(args.get("seconds"), 2.0) or 2.0))
        await asyncio.sleep(seconds)
        return f"Waited {seconds:g} seconds."

    async def _do_multi_select(self, args):
        targets = args.get("targets") or []
        if not isinstance(targets, list) or not targets:
            raise DesktopError("'targets' must be a non-empty list of element numbers or [x, y] points.")
        if len(targets) > MAX_MULTI_TARGETS:
            raise DesktopError(f"At most {MAX_MULTI_TARGETS} targets per multi_select.")
        points = []
        for t in targets:
            sub = {"element": t} if isinstance(t, (int, str)) else {"loc": t}
            points.append(await self._target(sub))
        ctrl = bool(args.get("press_ctrl"))
        if ctrl:
            await self._call("hold_ctrl", True)
        try:
            for x, y, _ in points:
                await self._call("click", x, y, "left", 1)
                await asyncio.sleep(0.2)
        finally:
            if ctrl:
                await self._call("hold_ctrl", False)
        return f"Clicked {len(points)} targets" + (" while holding Ctrl." if ctrl else ".")

    async def _do_multi_edit(self, args):
        fields = args.get("fields") or []
        if not isinstance(fields, list) or not fields:
            raise DesktopError("'fields' must be a non-empty list of {element or loc, text}.")
        if len(fields) > MAX_MULTI_TARGETS:
            raise DesktopError(f"At most {MAX_MULTI_TARGETS} fields per multi_edit.")
        for field in fields:
            if not isinstance(field, dict):
                raise DesktopError("Each field must be an object with 'element' or 'loc' and 'text'.")
            await self._do_type({**field, "clear": field.get("clear", True)})
        return f"Filled in {len(fields)} fields."

    async def _do_launch_app(self, args):
        name = str(args.get("name") or "").strip()
        profile = await self._profile()
        if not name:
            raise DesktopError(f"'name' (the app's {profile.app_menu} name) is required for launch_app.")
        if profile.is_shell_app_name(name):
            raise DesktopError(f"Launching '{name}' is blocked (a command shell). "
                               f"Use {profile.shell_tool}, which asks the user first.")
        apps = await self._call("start_apps")
        match = best_match(name, list(apps.keys()))
        if not match:
            raise DesktopError(f"No {profile.app_menu} app matches '{name}'.")
        if profile.is_shell_app_name(match):
            raise DesktopError(f"Launching '{match}' is blocked (a command shell). "
                               f"Use {profile.shell_tool}, which asks the user first.")
        if profile.name == "linux":
            # The menu name can be anything ("Files", "Tools"); the program it starts is what counts.
            program = await self._call("app_program", apps[match])
            if linux_program_is_shell(program) or profile.is_shell_app_name(program):
                raise DesktopError(f"Launching '{match}' is blocked (it starts {program}, a command shell). "
                                   f"Use {profile.shell_tool}, which asks the user first.")
        await self._call("launch", apps[match])
        return f"Launched '{match}'. Wait a moment and call desktop_state to see its window."

    async def _find_window(self, name: str) -> dict:
        windows = await self._call("list_windows")
        if not name:
            active = await self._call("foreground_window")
            if not active:
                raise DesktopError("No active window.")
            return active
        match = best_match(name, [w["name"] for w in windows])
        if not match:
            raise DesktopError(f"No open window matches '{name}'.")
        return next(w for w in windows if w["name"] == match)

    async def _do_switch_app(self, args):
        name = str(args.get("name") or "").strip()
        if not name:
            raise DesktopError("'name' (window title) is required for switch_app.")
        window = await self._find_window(name)
        await self._call("focus_window", window["handle"])
        return f"Switched to '{window['name']}'."

    async def _do_resize_app(self, args):
        window = await self._find_window(str(args.get("name") or "").strip())
        if window.get("status") in ("minimized", "maximized"):
            raise DesktopError(f"'{window['name']}' is {window['status']}; restore it before resizing.")
        rect = window.get("rect") or [0, 0, 800, 600]
        x, y = parse_point(args["loc"], "loc") if args.get("loc") is not None else (rect[0], rect[1])
        w, h = parse_point(args["size"], "size") if args.get("size") is not None else (rect[2], rect[3])
        if w < 100 or h < 100:
            raise DesktopError("'size' must be at least [100, 100].")
        await self._call("move_window", window["handle"], x, y, w, h)
        return f"Moved '{window['name']}' to ({x},{y}) with size {w}x{h}."

    async def _do_virtual_desktop(self, args):
        op = str(args.get("operation") or "").strip().lower()
        if op not in VIRTUAL_DESKTOP_SHORTCUTS:
            raise DesktopError(f"'operation' must be one of {', '.join(VIRTUAL_DESKTOP_SHORTCUTS)}.")
        if (await self._profile()).name == "linux":
            detail = await self._call("virtual_desktop", op)
            return f"Workspace: {detail}."
        await self._call("send_keys", shortcut_to_sendkeys(VIRTUAL_DESKTOP_SHORTCUTS[op]))
        return f"Virtual desktop: {op}."


desktop_controller = DesktopController()
