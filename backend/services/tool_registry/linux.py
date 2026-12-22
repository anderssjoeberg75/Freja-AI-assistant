"""run_linux_command: the Linux counterpart of run_windows_command (tool_registry/system.py).

Same four actions and the same permission model (open_app needs a fresh confirmation per
call; run_cmd has its own "Allow always" key - see PER_CALL_ACTIONS and
SEPARATELY_GATED_ACTIONS in backend/routes/tools.py):

  open_app    - an application from the desktop's application menu (.desktop entry), by name.
                Never an arbitrary path or command line, and never a terminal or shell.
  open_url    - http(s):// or mailto: in the default browser/mail app (xdg-open).
  open_folder - a local folder in the file manager (xdg-open).
  run_cmd     - one read-only system query from a strict allowlist, run without a shell.

Validation runs on every platform (so it is tested everywhere); the Linux-only guard sits
right before each OS call.
"""

from __future__ import annotations

import asyncio
import os
import re
import shlex
import shutil
import subprocess
import sys

from ._registry import registry

LINUX_ONLY_ERROR = {"error": "This tool is only available when Freja runs on Linux."}
RUN_CMD_TIMEOUT_SECONDS = 30
MAX_OUTPUT_CHARS = 20000

# Read-only system queries. Each entry lists flags that change the system or never end.
SAFE_COMMANDS = {
    "ping": {"-f", "--flood"},
    "ip": {"-b", "-batch", "-force"},
    "hostname": {"-F", "--file", "-b", "--boot"},
    "whoami": set(), "id": set(), "uptime": set(), "nproc": set(), "lscpu": set(),
    "uname": set(), "free": set(), "df": set(), "lsblk": set(), "ps": set(),
    "ss": {"-K", "--kill"},
    "date": {"-s", "--set", "-f", "--file"},
    "git": set(),
}
_IP_WRITE_WORDS = {"set", "add", "del", "delete", "flush", "change", "replace", "append",
                   "exec", "netns", "save", "restore", "up", "down"}
GIT_READONLY_SUBCOMMANDS = {"status", "log", "diff", "show"}
_URI_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:", re.IGNORECASE)


def _is_linux() -> bool:
    return sys.platform.startswith("linux")


def validate_run_cmd(target: str):
    """Returns (argv, None) for an allowed command or (None, error dict)."""
    try:
        argv = shlex.split(target, posix=True)
    except ValueError as exc:
        return None, {"error": f"Invalid command format: {exc}"}
    if not argv:
        return None, {"error": "Empty command string."}
    exe = argv[0]
    if "/" in exe or "\\" in exe:
        return None, {"error": "Security error: Paths are not allowed in the command executable."}
    name = exe.lower()
    if name not in SAFE_COMMANDS:
        return None, {"error": f"Security error: The command '{exe}' is not in the list of approved commands "
                               f"({', '.join(sorted(SAFE_COMMANDS))})."}
    args = argv[1:]
    banned = SAFE_COMMANDS[name]
    for arg in args:
        flag = arg.split("=", 1)[0]
        if flag in banned:
            return None, {"error": f"Security error: '{flag}' is not allowed for {name}."}
    if name == "ping" and not any(a == "-c" or a.startswith("-c") for a in args):
        args = ["-c", "4"] + args  # ping never ends on its own on Linux
    if name == "ip" and any(a.lower() in _IP_WRITE_WORDS for a in args):
        return None, {"error": "Security error: only read-only 'ip' queries (e.g. 'ip addr', 'ip route') are allowed."}
    if name == "hostname" and any(not a.startswith("-") for a in args):
        return None, {"error": "Security error: 'hostname' with an argument would change the host name."}
    if name == "date" and any(not a.startswith(("-", "+")) for a in args):
        return None, {"error": "Security error: 'date' only accepts flags and +FORMAT here."}
    if name == "git":
        if any(a.startswith("-") for a in args):
            return None, {"error": "Security error: git arguments starting with '-' are not allowed here."}
        sub = args[0].lower() if args else ""
        if not (sub == "branch" and len(args) == 1) and sub not in GIT_READONLY_SUBCOMMANDS:
            return None, {"error": "Security error: only read-only git commands (status, log, diff, show, branch) are allowed here."}
    return [name] + args, None


def _spawn_detached(cmd: list) -> None:
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     stdin=subprocess.DEVNULL, start_new_session=True)


@registry.register(
    name="run_linux_command",
    description=(
        "Performs system actions on the user's Linux computer: launching an application from "
        "the application menu (open_app), opening a web address (open_url), opening a folder in "
        "the file manager (open_folder) or running a read-only system query (run_cmd: ping, ip, "
        "hostname, whoami, id, uptime, uname, free, df, lsblk, ps, ss, nproc, lscpu, date, git)."
    ),
    permission_key="freja_tool_run_linux_command_allowed",
    parameters={
        "type": "OBJECT",
        "properties": {
            "action_type": {
                "type": "STRING",
                "description": "The type of action to perform.",
                "enum": ["open_app", "open_url", "open_folder", "run_cmd"],
            },
            "target": {
                "type": "STRING",
                "description": "The target: an app name ('Firefox', 'Text Editor'), a URL, a folder "
                               "('~/Pictures', '/home/anders/Documents') or a command ('df -h').",
            },
        },
        "required": ["action_type", "target"],
    },
)
async def exec_run_linux_command(args):
    from backend.services.desktop_service import LINUX_PROFILE, best_match, linux_program_is_shell

    action_type = str(args.get("action_type") or args.get("action") or "").strip().lower()
    target = str(args.get("target") or "").strip()
    if not action_type or not target:
        return {"error": "The 'action_type' and 'target' parameters are required."}

    if action_type == "open_app":
        if LINUX_PROFILE.is_shell_app_name(target) or LINUX_PROFILE.is_shell_process(os.path.basename(target)):
            return {"error": f"Security error: '{target}' is a terminal or shell. Use run_shell, which asks the user first."}
        if "/" in target or _URI_SCHEME.match(target):
            return {"error": "Security error: open_app takes an application name from the menu, not a path or URL."}
        if not _is_linux():
            return LINUX_ONLY_ERROR
        from backend.services.desktop_linux import exec_program, scan_applications
        apps = await asyncio.to_thread(scan_applications, None, (os.environ.get("LANG") or "").split(".")[0])
        launchable = {n: i for n, i in apps.items() if not i["terminal"]}
        match = best_match(target, list(launchable.keys()))
        if not match:
            return {"error": f"No application named '{target}' was found in the application menu."}
        info = launchable[match]
        program = exec_program(info["exec"])
        if linux_program_is_shell(program) or LINUX_PROFILE.is_shell_app_name(match) \
                or LINUX_PROFILE.is_shell_app_name(program):
            return {"error": f"Security error: '{match}' starts {program}, a terminal or shell. Use run_shell, which asks the user first."}
        launcher = shutil.which("gio")
        cmd = [launcher, "launch", info["path"]] if launcher else \
            ["gtk-launch", os.path.splitext(os.path.basename(info["path"]))[0]]
        try:
            _spawn_detached(cmd)
        except Exception as exc:
            return {"error": f"Could not launch '{match}': {exc}"}
        return {"status": "success", "message": f"Launched the application '{match}'."}

    if action_type == "open_url":
        low = target.lower()
        if not low.startswith(("http://", "https://", "mailto:")):
            return {"error": "Security error: Only http://, https:// and mailto: addresses are allowed."}
        if not _is_linux():
            return LINUX_ONLY_ERROR
        try:
            _spawn_detached(["xdg-open", target])
        except Exception as exc:
            return {"error": f"Could not open the web address '{target}': {exc}"}
        return {"status": "success", "message": f"Opened the web address '{target}'."}

    if action_type == "open_folder":
        if target.startswith(("\\\\", "//")) or (_URI_SCHEME.match(target)):
            return {"error": "Security error: Only local folders are allowed (no network or URI paths)."}
        path = os.path.realpath(os.path.expanduser(target))
        if not os.path.isabs(path):
            return {"error": "Security error: Give an absolute folder path or one starting with ~."}
        if not _is_linux():
            return LINUX_ONLY_ERROR
        if not os.path.exists(path):
            return {"error": f"The path '{target}' was not found."}
        if not os.path.isdir(path):
            return {"error": f"The path '{target}' is not a folder."}
        try:
            _spawn_detached(["xdg-open", path])
        except Exception as exc:
            return {"error": f"Could not open the folder '{target}': {exc}"}
        return {"status": "success", "message": f"Opened the folder '{path}' in the file manager."}

    if action_type == "run_cmd":
        argv, problem = validate_run_cmd(target)
        if problem:
            return problem
        if not _is_linux():
            return LINUX_ONLY_ERROR
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                stdin=asyncio.subprocess.DEVNULL,
            )
        except FileNotFoundError:
            return {"error": f"'{argv[0]}' is not installed on this computer."}
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=RUN_CMD_TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.communicate()
            return {"error": f"The command did not finish within {RUN_CMD_TIMEOUT_SECONDS} seconds and was stopped."}
        return {
            "status": "success" if proc.returncode == 0 else "error",
            "exit_code": proc.returncode,
            "stdout": stdout.decode("utf-8", errors="ignore").strip()[:MAX_OUTPUT_CHARS],
            "stderr": stderr.decode("utf-8", errors="ignore").strip()[:MAX_OUTPUT_CHARS],
        }

    return {"error": f"Unknown action type '{action_type}'."}
