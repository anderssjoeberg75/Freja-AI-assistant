"""Shared "pull latest code from GitHub and restart" logic.

Two call sites - `POST /api/system/update` (admin portal) and the `system_update` tool
(Freja's own chat-driven tool-calling) - used to each implement git-pull-then-restart
independently, with different restart strategies (one called `systemctl restart` then
SIGKILLed its parent; the other just `os._exit(0)`'d and trusted a supervisor). A fix to one
(handling a failed `systemctl restart`, guarding against concurrent updates, etc.) never
applied to the other. This is the single implementation both now use.
"""

import asyncio
import logging
import os

from backend.config import PROJECT_ROOT
from backend.services.codex_service import run_subprocess_exec

logger = logging.getLogger("freja.update")


async def git_pull_latest() -> dict:
    """Runs `git pull` and returns {"ok": bool, "log": str, "exit_code": int}."""
    res = await run_subprocess_exec(["git", "pull"], cwd=str(PROJECT_ROOT))
    output = res.get("stdout", "").strip()
    errors = res.get("stderr", "").strip()
    full_log = output + ("\n" + errors if errors else "")
    exit_code = res.get("exit_code", -1)
    return {"ok": exit_code == 0, "log": full_log, "exit_code": exit_code}


# Changes every time the server process starts. The HUD compares it before and after an
# update, so it only reloads once the NEW server answers (#46, #60).
import uuid as _uuid
BOOT_ID = _uuid.uuid4().hex

# Set on a process this module re-launched: server.py then waits until the old process has
# released the port before binding it.
RESTARTED_ENV = "FREJA_RESTARTED"


def _relaunch_detached() -> bool:
    """Starts a fresh `python server.py` that outlives this process. Returns True on success."""
    import subprocess
    import sys
    env = dict(os.environ)
    env[RESTARTED_ENV] = "1"
    cmd = [sys.executable, str(PROJECT_ROOT / "server.py")]
    try:
        if os.name == "nt":
            flags = getattr(subprocess, "DETACHED_PROCESS", 0x8) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
            subprocess.Popen(cmd, cwd=str(PROJECT_ROOT), env=env, creationflags=flags, close_fds=True)
        else:
            subprocess.Popen(cmd, cwd=str(PROJECT_ROOT), env=env, start_new_session=True, close_fds=True,
                             stdin=subprocess.DEVNULL)
        return True
    except Exception as err:
        logger.error("Could not re-launch Freja: %s", err)
        return False


async def _systemctl_restart() -> bool:
    """Asks systemd to restart the service without blocking the event loop."""
    try:
        proc = await asyncio.create_subprocess_exec(
            "systemctl", "restart", "freja-backend",
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
        return await asyncio.wait_for(proc.wait(), timeout=10) == 0
    except Exception:
        return False


async def schedule_restart(delay_seconds: float = 1.5):
    """Delays so the caller can return its response first, then restarts the process (#46).

    - With FREJA_RELOAD the uvicorn reloader already restarts on the pulled files; nothing to do.
    - Under systemd (`freja-backend` service) systemctl restarts it.
    - Otherwise (Windows via start-freja.bat, or a bare `python server.py`) a detached new
      server is launched and this process exits; the new one waits for the port to be free.
    The parent PID is never killed: it is the cmd.exe that ran start-freja.bat, and after it
    exits Windows may reuse its PID for an unrelated process.
    """
    await asyncio.sleep(delay_seconds)
    if os.environ.get("FREJA_RELOAD", "").lower() in ("true", "1", "yes"):
        logger.info("Restart: uvicorn reload mode picks up the new code by itself.")
        return
    if os.name != "nt" and await _systemctl_restart():
        return
    if _relaunch_detached():
        logger.info("Restart: launched a new Freja process; this one exits now.")
    else:
        logger.error("Restart: could not launch a new process; exiting so a supervisor can restart Freja.")
    os._exit(0)


def wait_for_port_release(port: int, timeout: float = 30.0) -> bool:
    """Used by a re-launched server: waits until the previous process has freed the port."""
    import socket
    import time
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("0.0.0.0", port))
                return True
            except OSError:
                time.sleep(0.5)
    return False
