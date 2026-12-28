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

# Read-only system queries. Every command's flags are strictly allowlisted below so
# attached short-flag values (`date -f/etc/passwd`), abbreviated long options
# (`date --fil=...`, `ip -ba ...`, `ss --dia=...`), and BSD `ps e` (process environments)
# are always refused (#182).
SAFE_COMMANDS = frozenset({
    "ping", "ip", "hostname", "whoami", "id", "uptime", "nproc", "lscpu",
    "uname", "free", "df", "lsblk", "ps", "ss", "date", "git",
})
_IP_ALLOWED_FLAGS = frozenset({
    "-4", "-6", "-br", "-brief", "-s", "-stats", "-d", "-details",
    "-h", "-human", "-human-readable", "-j", "-json", "-p", "-pretty",
    "-r", "-resolve", "-o", "-oneline", "-c", "-color",
    "--brief", "--stats", "--details", "--human", "--human-readable",
    "--json", "--pretty", "--resolve", "--oneline", "--color",
})
_IP_READONLY_OBJECTS = frozenset({
    "addr", "address", "a", "route", "r", "link", "l",
    "neigh", "neighbour", "neighbor", "n", "rule", "maddr", "mroute",
    "tunnel", "tuntap",
})
_IP_WRITE_WORDS = frozenset({
    "set", "add", "del", "delete", "flush", "change", "replace", "append",
    "exec", "netns", "save", "restore", "up", "down",
})
_HOSTNAME_ALLOWED_FLAGS = frozenset({
    "-a", "--alias", "-A", "--all-fqdns", "-d", "--domain", "-f", "--fqdn",
    "--long", "-i", "--ip-address", "-I", "--all-ip-addresses", "-s", "--short",
    "-y", "--yp", "--nis",
})
_DATE_ALLOWED_FLAGS = frozenset({
    "-u", "--utc", "--universal", "-R", "--rfc-email", "--rfc-2822",
    "-I", "--iso-8601",
})
_UPTIME_ALLOWED_FLAGS = frozenset({"-p", "--pretty", "-s", "--since"})
_NPROC_ALLOWED_FLAGS = frozenset({"--all"})
_LSCPU_ALLOWED_FLAGS = frozenset({
    "-J", "--json", "-e", "--extended", "-p", "--parse", "-y", "--physical",
    "-C", "--caches",
})
_UNAME_SHORT_FLAGS = frozenset("asnrvmpio")
_UNAME_LONG_FLAGS = frozenset({
    "--all", "--kernel-name", "--nodename", "--kernel-release",
    "--kernel-version", "--machine", "--processor", "--hardware-platform",
    "--operating-system",
})
_FREE_SHORT_FLAGS = frozenset("bkmghtwl")
_FREE_LONG_FLAGS = frozenset({
    "--bytes", "--kibi", "--mebi", "--gibi", "--tebi",
    "--human", "--si", "--total", "--wide", "--lohi",
})
_DF_SHORT_FLAGS = frozenset("hHTikmlPa")
_DF_LONG_FLAGS = frozenset({
    "--human-readable", "--si", "--print-type", "--inodes",
    "--local", "--portability", "--all", "--total",
})
_ID_SHORT_FLAGS = frozenset("ugGnr")
_ID_LONG_FLAGS = frozenset({"--user", "--group", "--groups", "--name", "--real"})
_SS_SHORT_FLAGS = frozenset("tulnpa46rimeoswxHOS")
_SS_LONG_FLAGS = frozenset({
    "--tcp", "--udp", "--listening", "--numeric", "--processes", "--all",
    "--ipv4", "--ipv6", "--resolve", "--info", "--memory", "--extended",
    "--options", "--summary", "--raw", "--unix", "--no-header", "--oneline",
    "--sctp",
})
_LSBLK_SHORT_FLAGS = frozenset("abfJlmnprStd")
_LSBLK_LONG_FLAGS = frozenset({
    "--all", "--bytes", "--fs", "--json", "--list", "--perms",
    "--noheadings", "--paths", "--raw", "--scsi", "--topology", "--nodeps",
})
# BSD ps flags (no leading dash): strictly excludes 'e'/'E' which print process environments.
_PS_BSD_FLAGS = frozenset("auxwfHrT")
_PS_POSIX_SHORT_FLAGS = frozenset("efFlaAHwr")
_PS_POSIX_VALUE_FLAGS = frozenset("opu")
_PS_LONG_FLAGS = frozenset({"--forest", "--no-headers", "--headers"})
_PING_BOOL_SHORT_FLAGS = frozenset("46nqv")
_PING_INT_VALUE_FLAGS = frozenset("cst")
_PING_FLOAT_VALUE_FLAGS = frozenset("Wwi")

_SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9._:/+-]+$")
_SAFE_COLUMNS_RE = re.compile(r"^[A-Za-z0-9_%,.:+-]+$")
_SAFE_USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_SAFE_HOST_RE = re.compile(r"^[A-Za-z0-9._:-]+$")
GIT_READONLY_SUBCOMMANDS = {"status", "log", "diff", "show"}
_URI_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:", re.IGNORECASE)


def _is_linux() -> bool:
    return sys.platform.startswith("linux")


def _flag_error(name: str, token: str) -> dict:
    return {"error": f"Security error: '{token}' is not allowed for {name}."}


def _is_positive_int(val: str, max_val: int = 65535) -> bool:
    if not val.isdigit():
        return False
    n = int(val)
    return 1 <= n <= max_val


def _is_positive_float(val: str, min_val: float = 0.2, max_val: float = 60.0) -> bool:
    try:
        num = float(val)
    except ValueError:
        return False
    return min_val <= num <= max_val


def _validate_standard_flags(
    name: str,
    args: list[str],
    short_bool: frozenset[str],
    long_bool: frozenset[str],
    *,
    allow_positionals: int = 0,
    positional_re: re.Pattern | None = None,
    short_value: dict[str, re.Pattern] | None = None,
    long_value: dict[str, re.Pattern] | None = None,
) -> dict | None:
    """Validate flags against strict short/long allowlists (no prefix abbreviations)."""
    short_value = short_value or {}
    long_value = long_value or {}
    positionals = 0
    i = 0
    while i < len(args):
        arg = args[i]
        if arg.startswith("--"):
            if "=" in arg:
                opt, val = arg.split("=", 1)
                pat = long_value.get(opt)
                if not pat or not pat.match(val):
                    return _flag_error(name, arg)
            elif arg in long_bool:
                pass
            elif arg in long_value:
                if i + 1 >= len(args) or not long_value[arg].match(args[i + 1]):
                    return _flag_error(name, arg)
                i += 1
            else:
                return _flag_error(name, arg)
        elif arg.startswith("-") and len(arg) > 1:
            chars = arg[1:]
            j = 0
            while j < len(chars):
                ch = chars[j]
                if ch in short_bool:
                    j += 1
                elif ch in short_value:
                    rest = chars[j + 1 :]
                    pat = short_value[ch]
                    if rest:
                        if not pat.match(rest):
                            return _flag_error(name, arg)
                    else:
                        if i + 1 >= len(args) or not pat.match(args[i + 1]):
                            return _flag_error(name, arg)
                        i += 1
                    break
                else:
                    return _flag_error(name, arg)
        else:
            if allow_positionals == 0:
                return _flag_error(name, arg)
            if allow_positionals > 0 and positionals >= allow_positionals:
                return _flag_error(name, arg)
            if positional_re is not None and not positional_re.match(arg):
                return _flag_error(name, arg)
            positionals += 1
        i += 1
    return None


def _validate_ping(args: list[str]) -> tuple[list[str] | None, dict | None]:
    has_count = False
    hosts = 0
    i = 0
    while i < len(args):
        arg = args[i]
        if arg.startswith("--"):
            return None, _flag_error("ping", arg)
        if arg.startswith("-") and len(arg) > 1:
            chars = arg[1:]
            j = 0
            while j < len(chars):
                ch = chars[j]
                if ch in _PING_BOOL_SHORT_FLAGS:
                    j += 1
                elif ch in _PING_INT_VALUE_FLAGS or ch in _PING_FLOAT_VALUE_FLAGS:
                    rest = chars[j + 1 :]
                    if rest:
                        val = rest
                    else:
                        if i + 1 >= len(args):
                            return None, _flag_error("ping", arg)
                        i += 1
                        val = args[i]
                    if ch == "c":
                        if not _is_positive_int(val, max_val=20):
                            return None, _flag_error("ping", arg)
                        has_count = True
                    elif ch in _PING_INT_VALUE_FLAGS:
                        if not _is_positive_int(val, max_val=65507):
                            return None, _flag_error("ping", arg)
                    else:
                        if not _is_positive_float(val, min_val=0.2, max_val=30.0):
                            return None, _flag_error("ping", arg)
                    break
                else:
                    return None, _flag_error("ping", arg)
        else:
            if hosts >= 1 or not _SAFE_HOST_RE.match(arg):
                return None, _flag_error("ping", arg)
            hosts += 1
        i += 1
    if hosts != 1:
        return None, {"error": "Security error: 'ping' requires a single target hostname or IP."}
    if not has_count:
        args = ["-c", "4"] + args  # ping never ends on its own on Linux
    return args, None


def _validate_ip(args: list[str]) -> dict | None:
    words = []
    for arg in args:
        if arg.startswith("-"):
            if arg not in _IP_ALLOWED_FLAGS:
                return _flag_error("ip", arg)
        else:
            if arg.lower() in _IP_WRITE_WORDS:
                return {"error": "Security error: only read-only 'ip' queries (e.g. 'ip addr', 'ip route') are allowed."}
            if not _SAFE_TOKEN_RE.match(arg):
                return _flag_error("ip", arg)
            words.append(arg.lower())
    if not words or words[0] not in _IP_READONLY_OBJECTS:
        return {"error": "Security error: only read-only 'ip' queries (e.g. 'ip addr', 'ip route') are allowed."}
    return None


def _validate_ps(args: list[str]) -> dict | None:
    i = 0
    while i < len(args):
        arg = args[i]
        if arg.startswith("--"):
            if "=" in arg:
                opt, val = arg.split("=", 1)
                if opt not in ("--sort", "--format") or not _SAFE_COLUMNS_RE.match(val):
                    return _flag_error("ps", arg)
            elif arg in _PS_LONG_FLAGS:
                pass
            else:
                return _flag_error("ps", arg)
        elif arg.startswith("-") and len(arg) > 1:
            chars = arg[1:]
            j = 0
            while j < len(chars):
                ch = chars[j]
                if ch in _PS_POSIX_SHORT_FLAGS:
                    j += 1
                elif ch in _PS_POSIX_VALUE_FLAGS:
                    rest = chars[j + 1 :]
                    if rest:
                        val = rest
                    else:
                        if i + 1 >= len(args):
                            return _flag_error("ps", arg)
                        i += 1
                        val = args[i]
                    if not _SAFE_COLUMNS_RE.match(val):
                        return _flag_error("ps", arg)
                    break
                else:
                    return _flag_error("ps", arg)
        else:
            # BSD-style option cluster (e.g. `aux`): strictly exclude 'e'/'E' (env dump).
            if not arg or any(ch not in _PS_BSD_FLAGS for ch in arg):
                return _flag_error("ps", arg)
        i += 1
    return None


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

    if name == "ping":
        args, err = _validate_ping(args)
        return (None, err) if err else ([name] + args, None)
    if name == "ip":
        err = _validate_ip(args)
        return (None, err) if err else ([name] + args, None)
    if name == "hostname":
        for arg in args:
            if not arg.startswith("-"):
                return None, {"error": "Security error: 'hostname' with an argument would change the host name."}
            if arg not in _HOSTNAME_ALLOWED_FLAGS:
                return None, _flag_error("hostname", arg)
        return [name] + args, None
    if name == "whoami":
        if args:
            return None, _flag_error("whoami", args[0])
        return [name], None
    if name == "uptime":
        for arg in args:
            if arg not in _UPTIME_ALLOWED_FLAGS:
                return None, _flag_error("uptime", arg)
        return [name] + args, None
    if name == "nproc":
        for arg in args:
            if arg not in _NPROC_ALLOWED_FLAGS:
                return None, _flag_error("nproc", arg)
        return [name] + args, None
    if name == "lscpu":
        for arg in args:
            if arg not in _LSCPU_ALLOWED_FLAGS:
                return None, _flag_error("lscpu", arg)
        return [name] + args, None
    if name == "id":
        err = _validate_standard_flags(
            "id", args, _ID_SHORT_FLAGS, _ID_LONG_FLAGS,
            allow_positionals=1, positional_re=_SAFE_USERNAME_RE,
        )
        return (None, err) if err else ([name] + args, None)
    if name == "uname":
        err = _validate_standard_flags("uname", args, _UNAME_SHORT_FLAGS, _UNAME_LONG_FLAGS)
        return (None, err) if err else ([name] + args, None)
    if name == "free":
        err = _validate_standard_flags("free", args, _FREE_SHORT_FLAGS, _FREE_LONG_FLAGS)
        return (None, err) if err else ([name] + args, None)
    if name == "df":
        err = _validate_standard_flags("df", args, _DF_SHORT_FLAGS, _DF_LONG_FLAGS, allow_positionals=-1)
        return (None, err) if err else ([name] + args, None)
    if name == "lsblk":
        err = _validate_standard_flags(
            "lsblk", args, _LSBLK_SHORT_FLAGS, _LSBLK_LONG_FLAGS,
            short_value={"o": _SAFE_COLUMNS_RE},
            long_value={"--output": _SAFE_COLUMNS_RE},
        )
        return (None, err) if err else ([name] + args, None)
    if name == "ps":
        err = _validate_ps(args)
        return (None, err) if err else ([name] + args, None)
    if name == "ss":
        err = _validate_standard_flags("ss", args, _SS_SHORT_FLAGS, _SS_LONG_FLAGS)
        return (None, err) if err else ([name] + args, None)
    if name == "date":
        for arg in args:
            if arg.startswith("+"):
                continue
            if arg in _DATE_ALLOWED_FLAGS:
                continue
            if not arg.startswith("-"):
                return None, {"error": "Security error: 'date' only accepts allowlisted flags and +FORMAT here."}
            return None, _flag_error("date", arg)
        return [name] + args, None
    if name == "git":
        if any(a.startswith("-") for a in args):
            return None, {"error": "Security error: git arguments starting with '-' are not allowed here."}
        sub = args[0].lower() if args else ""
        if not (sub == "branch" and len(args) == 1) and sub not in GIT_READONLY_SUBCOMMANDS:
            return None, {"error": "Security error: only read-only git commands (status, log, diff, show, branch) are allowed here."}
        return [name] + args, None
    return None, {"error": f"Security error: Unsupported command '{exe}'."}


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
