"""system_update, read_project_file and run_windows_command tools."""

import logging
import re

from ._registry import registry

logger = logging.getLogger("freja.system_update")

@registry.register(
    name="system_update",
    description="Downloads the latest code from GitHub (git pull) and restarts F.R.E.J.A. to apply the updates.",
    permission_key="freja_tool_system_update_allowed",
    parameters={"type": "OBJECT", "properties": {}},
)
async def exec_system_update(args):
    """Executes git pull from GitHub and schedules a process exit/restart.

    The restart is deliberately delayed ~1.5s so this function can return its result to
    Gemini (and the user can be told an update is starting) before the process dies.
    Coming back up is the supervisor's job - systemd `Restart=always` on Linux, or the
    Task Scheduler restart settings on Windows. Without a supervisor, Freja stays down."""
    from backend.services.update_service import pull_and_schedule_restart

    logger.info("[SYSTEM UPDATE] Initiating remote codebase update via git pull...")
    result = await pull_and_schedule_restart()

    if result.get("busy"):
        return {"error": result["log"]}
    if not result["ok"]:
        return {"error": f"Git pull failed (exit code {result['exit_code']}): {result['log']}"}

    logger.info("[SYSTEM UPDATE] Git pull successful. Restart scheduled.")

    return {
        "status": "success",
        "message": "Update downloaded from GitHub. F.R.E.J.A. is restarting to apply the changes...",
        "log": result["log"]
    }


@registry.register(
    name="read_project_file",
    description="Reads the contents of a source file or audit report inside the project (e.g. 'docs/code_audit_20260709.md' or 'backend/routes/settings.py'). Blocked for files holding sensitive data such as databases or .env files.",
    permission_key="freja_tool_read_project_file_allowed",
    parameters={
        "type": "OBJECT",
        "properties": {
            "file_path": {
                "type": "STRING",
                "description": "Relative path to the file inside the project directory."
            }
        },
        "required": ["file_path"]
    },
)
async def exec_read_project_file(args):
    """Safely reads the contents of a non-sensitive codebase or audit file."""
    import os
    from backend.config import PROJECT_ROOT
    from backend.services.codex_service import (
        resolve_readable_project_file,
        redact_secrets,
    )

    file_path = args.get("file_path", "").strip()
    if not file_path:
        return {"error": "File name/path is missing."}

    try:
        # One gate on the RESOLVED path: traversal, Windows aliases of secret files
        # (keys.db., keys.db::$DATA, 8.3 short names), secret suffixes and hidden dirs (#53).
        abs_path = resolve_readable_project_file(file_path)
        if not os.path.exists(abs_path):
            return {"error": f"The file '{file_path}' was not found."}
        if os.path.isdir(abs_path):
            return {"error": f"The path '{file_path}' is a directory, not a file."}

        with open(abs_path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()

        # Third gate: even an allowed file may embed a key, so scrub before returning.
        safe_content = redact_secrets(content)
        return {
            "file_path": file_path,
            "content": safe_content
        }
    except Exception as e:
        return {"error": f"Failed to read the file: {str(e)}"}


# A path that makes Windows open an SMB/WebDAV connection: \\host\share, //host/share,
# \\?\UNC\host\share, \\host@SSL\x ... Touching one (even os.path.exists) sends the user's
# NTLMv2 hash to that host (#24).
def _is_network_path(target: str) -> bool:
    return target.replace("/", "\\").startswith("\\\\")


_URI_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:", re.IGNORECASE)
_DRIVE_PATH = re.compile(r"^[a-z]:[\\/]", re.IGNORECASE)

# Wall-clock limit for run_cmd: `ping -t` and friends never exit on their own, and a hung
# tool task would stay "processing" forever (#36).
RUN_CMD_TIMEOUT_SECONDS = 30


@registry.register(
    name="run_windows_command",
    description="Performs system actions on the user's Windows computer, such as launching applications (open_app), opening web addresses (open_url), opening folders in Explorer (open_folder) or running Windows commands (run_cmd).",
    permission_key="freja_tool_run_windows_command_allowed",
    parameters={
        "type": "OBJECT",
        "properties": {
            "action_type": {
                "type": "STRING",
                "description": "The type of action to perform.",
                "enum": ["open_app", "open_url", "open_folder", "run_cmd"]
            },
            "target": {
                "type": "STRING",
                "description": "The target of the action (e.g. 'notepad.exe', 'https://google.com', 'C:\\Pictures' or 'ipconfig')."
            }
        },
        "required": ["action_type", "target"]
    },
)
async def exec_run_windows_command(args):
    """Executes actions on the user's host Windows machine safely."""
    import os
    import re
    import webbrowser
    import subprocess
    import asyncio

    # Input validation below runs on every platform, so the security checks are enforced
    # (and testable) everywhere. The Windows-only guard sits immediately before each OS call,
    # so nothing is ever launched or executed on a non-Windows host.
    windows_only_error = {"error": "This tool is currently only available on Windows systems."}
    is_windows = os.name == "nt"

    action_type = args.get("action_type", "").strip()
    target = args.get("target", "").strip()

    if not action_type or not target:
        return {"error": "The 'action_type' and 'target' parameters are required."}

    if action_type in ("open_app", "open_folder"):
        if _is_network_path(target):
            return {"error": "Security error: UNC network paths are not allowed."}
        target_lower = target.lower()
        is_web = target_lower.startswith(("http://", "https://", "mailto:"))
        # Any other `scheme:` target (search-ms:, ms-msdt:, ms-settings:, file:, ...) would be
        # handed to a registered protocol handler by os.startfile. Only drive paths
        # (C:\...) are allowed, and web/mail links only for open_app (#24).
        if _URI_SCHEME.match(target) and not _DRIVE_PATH.match(target) and not (is_web and action_type == "open_app"):
            return {"error": "Security error: Protocol handlers are not allowed; only http://, https:// and mailto: links (open_app) or local paths."}

    if action_type == "open_app":
        # os.startfile launches files, executables AND registered protocol handlers (URLs of
        # any scheme, including file:/javascript: - exactly what open_url below exists to
        # block) - so this needs the same scheme check, plus a denylist of the shell/script
        # interpreters that would turn "launch an app" into arbitrary code execution.
        target_lower = target.lower()
        if "://" in target_lower and not (
            target_lower.startswith("http://") or target_lower.startswith("https://") or target_lower.startswith("mailto:")
        ):
            return {"error": "Security error: Only http://, https:// and mailto: URLs are allowed."}
        if target.startswith("\\\\"):
            return {"error": "Security error: UNC network paths are not allowed."}
        # Win32 strips trailing dots/spaces ("evil.bat." runs evil.bat) and "::" names an NTFS
        # stream, so both would slip past the extension check below (#119).
        is_link = target_lower.startswith(("http://", "https://", "mailto:"))
        if not is_link and (target.endswith((".", " ")) or "::" in target or target.count(":") > 1):
            return {"error": "Security error: Targets ending in a dot or space, or naming a file stream, are not allowed."}
        app_base = os.path.basename(target.lower()).rsplit(".", 1)[0]
        BLOCKED_APPS = {
            "powershell", "pwsh", "cmd", "cscript", "wscript", "mshta", "rundll32",
            "regsvr32", "certutil", "bitsadmin", "wmic", "reg", "schtasks", "at",
            "python", "pythonw", "bash", "wsl", "curl", "msiexec", "control", "explorer",
        }
        if app_base in BLOCKED_APPS:
            return {"error": f"Security error: '{app_base}' is not allowed via open_app."}
        BLOCKED_EXTENSIONS = {
            ".bat", ".cmd", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".wsc", ".sct", ".hta",
            ".ps1", ".psm1", ".ps1xml", ".psc1", ".scr", ".pif", ".msi", ".msp", ".lnk", ".reg",
            ".cpl", ".inf", ".diagcab", ".py", ".pyw", ".pyz", ".pyzw", ".pyc", ".jar", ".com",
            ".chm", ".msc", ".url", ".appref-ms", ".settingcontent-ms", ".application", ".gadget", ".xbap",
            ".scf", ".library-ms", ".search-ms", ".searchconnector-ms", ".theme", ".themepack", ".appx",
            ".appxbundle", ".msix", ".msixbundle", ".xll", ".docm", ".xlsm",
        }
        ext = os.path.splitext(target.lower())[1]
        if ext in BLOCKED_EXTENSIONS:
            return {"error": f"Security error: Executable script files with extension '{ext}' are not allowed via open_app."}
        if not is_windows:
            return windows_only_error
        try:
            os.startfile(target)
            return {"status": "success", "message": f"Launched the application '{target}'."}
        except Exception as e:
            return {"error": f"Could not launch the application '{target}': {str(e)}"}

    elif action_type == "open_url":
        # Restrict the scheme: 'file:' or 'javascript:' would turn this into a local-file
        # read or script execution primitive via the default browser.
        target_lower = target.lower()
        if not (target_lower.startswith("http://") or target_lower.startswith("https://") or target_lower.startswith("mailto:")):
            return {"error": "Security error: Only http://, https:// and mailto: addresses are allowed."}
        if not is_windows:
            return windows_only_error
        try:
            webbrowser.open(target)
            return {"status": "success", "message": f"Opened the web address '{target}'."}
        except Exception as e:
            return {"error": f"Could not open the web address '{target}': {str(e)}"}

    elif action_type == "open_folder":
        # Open a directory path in Windows Explorer.
        if not is_windows:
            return windows_only_error
        if not os.path.exists(target):
            return {"error": f"The path '{target}' was not found."}
        if not os.path.isdir(target):
            return {"error": f"The path '{target}' is not a folder/directory."}
        try:
            os.startfile(target)
            return {"status": "success", "message": f"Opened the folder '{target}' in Explorer."}
        except Exception as e:
            return {"error": f"Could not open the folder '{target}': {str(e)}"}

    elif action_type == "run_cmd":
        import shlex
        try:
            # Parse the command safely as a structured argument list
            args_list = shlex.split(target, posix=False)
        except Exception as pe:
            return {"error": f"Invalid command format: {str(pe)}"}

        if not args_list:
            return {"error": "Empty command string."}

        # Clean/sanitize arguments (strip enclosing quotes if posix=False preserved them)
        cmd_args = [arg.strip('"\'') for arg in args_list]
        base_cmd = cmd_args[0].lower()

        # Strip path / file extension (e.g. C:\Windows\System32\ping.exe -> ping). Was
        # previously `.rstrip(".exe")`, which strips trailing characters in the set
        # {'.','e','x'} rather than the literal suffix - "hostname.exe" lost five trailing
        # chars (down to "hostnam") and was silently denied despite being allowlisted.
        base_cmd_name = os.path.basename(base_cmd)
        if base_cmd_name.endswith(".exe"):
            base_cmd_name = base_cmd_name[:-4]

        # Strict allowlist of safe executables to prevent arbitrary command execution
        # `echo` is not listed: it is a cmd.exe builtin, so exec'ing it always failed (#36).
        SAFE_EXECUTABLES = {"ping", "ipconfig", "systeminfo", "hostname", "whoami", "tasklist", "netstat", "git"}
        if base_cmd_name not in SAFE_EXECUTABLES:
            return {"error": f"Security error: The executable '{base_cmd_name}' is not in the list of approved commands."}

        # Prevent directory traversal or local hijacked binary execution
        if "/" in base_cmd or "\\" in base_cmd:
            return {"error": "Security error: Absolute or relative paths are not allowed in the command executable."}

        # git supports config-driven command execution (`-c core.pager=<cmd>`,
        # `-c core.fsmonitor=<cmd>`, `alias.*=!<cmd>`) - a documented technique to get git
        # itself to spawn an arbitrary process even though this call uses exec (no shell).
        # Reject any flag-like argument so only bare subcommands (status/log/diff/...) reach
        # git through this free-form channel.
        if base_cmd_name == "git" and any(a.startswith("-") for a in cmd_args[1:]):
            return {"error": "Security error: git arguments starting with '-' are not allowed here."}
        # Flags alone are not enough: `git config core.fsmonitor <cmd>` / `git config
        # alias.x "!<cmd>"` persist a command in Freja's own .git/config that every later
        # git call runs, and `git push origin :main` would skip the push confirmation that
        # codex_git_ops enforces. Only read-only subcommands are allowed here; everything
        # else goes through codex_git_ops.
        GIT_READONLY_SUBCOMMANDS = {"status", "log", "diff", "show"}
        if base_cmd_name == "git":
            sub = cmd_args[1].lower() if len(cmd_args) > 1 else ""
            if sub == "branch" and len(cmd_args) == 2:
                pass  # bare `git branch` only lists branches
            elif sub not in GIT_READONLY_SUBCOMMANDS:
                return {"error": "Security error: only read-only git commands (status, log, diff, show, branch) are allowed here. Use codex_git_ops for anything else."}

        if not is_windows:
            return windows_only_error
        try:
            # Execute command directly with safe structured argument array (bypassing the shell)
            proc = await asyncio.create_subprocess_exec(
                cmd_args[0],
                *cmd_args[1:],
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            try:
                stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=RUN_CMD_TIMEOUT_SECONDS)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.communicate()
                return {"error": f"The command did not finish within {RUN_CMD_TIMEOUT_SECONDS} seconds and was stopped."}
            out_str = stdout.decode('utf-8', errors='ignore').strip()
            err_str = stderr.decode('utf-8', errors='ignore').strip()

            return {
                "status": "success" if proc.returncode == 0 else "error",
                "exit_code": proc.returncode,
                "stdout": out_str,
                "stderr": err_str
            }
        except Exception as e:
            return {"error": f"Could not run the command: {str(e)}"}

    else:
        return {"error": f"Unknown action type '{action_type}'."}


