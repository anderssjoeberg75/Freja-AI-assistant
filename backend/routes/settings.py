"""Settings API route router using FastAPI."""

import asyncio
import collections
import datetime
import io
import logging
import logging.handlers
import os
import re
import sys
import subprocess
import json
import secrets
from fastapi import APIRouter, Depends, HTTPException, Request, Query
from fastapi.responses import FileResponse, Response

from backend.config import PROJECT_ROOT, DB_FILE
from backend.database import get_all_api_keys, get_api_key, set_api_key
from backend.models import User
from backend.routes.auth import get_current_user, get_current_user_from_token, require_admin
from backend.errors import internal_error

router = APIRouter()

# Persistent log file path
LOG_FILE = os.path.join(PROJECT_ROOT, "backend", "cache", "freja_security.log")

# Create cache directory if it doesn't exist
os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)

# In-memory circular log buffer (up to 150 entries)
SYSTEM_LOGS = collections.deque(maxlen=150)

# Cap on-disk log size. The handler below is attached to uvicorn.access, so every HTTP
# request the server handles appends a line here - with no cap, this grows for the entire
# life of the deployment (the DELETE endpoint that would otherwise reclaim it is
# intentionally locked down for compliance reasons, so this is the only backstop).
LOG_FILE_MAX_BYTES = 10 * 1024 * 1024  # 10 MB

_file_handler = logging.handlers.RotatingFileHandler(
    LOG_FILE, maxBytes=LOG_FILE_MAX_BYTES, backupCount=1, encoding="utf-8", delay=True
)
_file_handler.setFormatter(logging.Formatter("%(message)s"))


def add_system_log(level: str, message: str):
    """Helper to record a log entry to the in-memory system log queue and append to persistent file."""
    entry = {
        "time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "level": level.upper(),
        "message": message
    }
    SYSTEM_LOGS.append(entry)
    try:
        record = logging.LogRecord("freja.system", getattr(logging, level.upper(), logging.INFO), "", 0, json.dumps(entry), (), None)
        # Hold the handler lock: calling emit()/close() from several threads without it could
        # interleave lines and race the rollover (PermissionError on Windows) (#49). The file
        # is closed after each write so it is never held open (log rotation, external cleanup).
        _file_handler.acquire()
        try:
            _file_handler.emit(record)
            _file_handler.close()
        finally:
            _file_handler.release()
    except Exception:
        pass

# Load existing persistent logs on boot
if os.path.exists(LOG_FILE):
    try:
        with open(LOG_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        SYSTEM_LOGS.append(json.loads(line))
                    except Exception:
                        pass
    except Exception:
        pass

# Add initial boot log if empty
if not SYSTEM_LOGS:
    add_system_log("INFO", "F.R.E.J.A. System Log Monitor Initialized.")

class MemoryLogHandler(logging.Handler):
    def emit(self, record):
        try:
            msg = self.format(record)
            sanitized = re.sub(r'([?&][^=&\s]*(?:token|key|password|secret|code)=)[^&\s]+', r'\1[REDACTED]', msg)
            add_system_log(record.levelname, sanitized)
        except Exception:
            pass

log_handler = MemoryLogHandler()
log_handler.setFormatter(logging.Formatter("[%(name)s] %(message)s"))
logging.getLogger("freja").addHandler(log_handler)
logging.getLogger("uvicorn.access").addHandler(log_handler)

@router.get("/api/keys")
async def get_keys(unmask: bool = Query(False, description="Unmask sensitive keys"), current_user: User = Depends(require_admin)):
    # Admin only (#13): the store holds shared/global secrets (user_id IS NULL rows) and
    # security-relevant settings, and the lookup falls back to those shared rows.
    try:
        return get_all_api_keys(unmask=unmask, user_id=current_user.id)
    except Exception as e:
        raise internal_error("settings.get_keys", e, 500)

# Keys this endpoint must never accept a write for: the app's own auth credential (writing
# it rotates the token every integration and the legitimate owner relies on, or lets whoever
# briefly held a leaked token persist their own), and internal bookkeeping the app manages
# itself (sync watermarks, the heartbeat's client identity, the Garmin backfill queue) that a
# generic "save my settings" call was never meant to touch or corrupt.
_PROTECTED_KEY_NAMES = {"freja_access_token"}
# login_* rows are web-login credentials, managed only through /api/learning/credentials (#59).
_PROTECTED_KEY_PREFIXES = ("last_sync_", "freja_client_", "login_")
# Global, process-wide settings read at startup by backend/config.py. Only the administrator
# may write them; the JWT signing secret is managed by the app itself and never written here.
_ADMIN_ONLY_KEY_NAMES = {"freja_database_url"}
_NEVER_WRITABLE_KEY_NAMES = {"freja_jwt_secret"}


def _is_protected_key(key_name: str) -> bool:
    return key_name in _PROTECTED_KEY_NAMES or key_name.startswith(_PROTECTED_KEY_PREFIXES) or key_name == "garmin_backfill_range"


@router.post("/api/keys")
async def post_keys(request: Request, current_user: User = Depends(require_admin)):
    try:
        data = await request.json()
        if not isinstance(data, dict):
            raise HTTPException(status_code=400, detail="Expected a JSON object of setting names to values.")
        # Validate the whole payload before writing anything, so a bad value can't leave the
        # store half-updated (#17).
        bad_types = sorted(k for k, v in data.items() if not isinstance(k, str) or not (v is None or isinstance(v, str)))
        if bad_types:
            raise HTTPException(status_code=400, detail=f"Setting values must be strings: {', '.join(bad_types)}.")
        blocked = [
            k for k in data
            if _is_protected_key(k)
            or k in _NEVER_WRITABLE_KEY_NAMES
            or (k in _ADMIN_ONLY_KEY_NAMES and current_user.id != 1)
        ]
        if blocked:
            raise HTTPException(status_code=400, detail=f"These settings cannot be changed here: {', '.join(sorted(blocked))}.")
        for key_name, key_value in data.items():
            # Skip saving if client sends back masked placeholder
            if key_value is None or key_value in ("[MASKED]", "configured") or key_value.startswith("••••"):
                continue
            set_api_key(key_name, key_value, user_id=current_user.id)
        add_system_log("INFO", f"Settings saved to database for user {current_user.id}.")
        return {'status': 'success'}
    except HTTPException:
        raise
    except Exception as e:
        add_system_log("ERROR", f"Error while saving settings: {e}")
        raise internal_error("settings.post_keys", e, 400)


def build_token_qr_payload(base_url: str, token: str) -> str:
    """Compact JSON a mobile client scans to auto-fill its connection settings."""
    return json.dumps({"url": base_url.rstrip("/"), "token": token}, separators=(",", ":"))


@router.get("/api/system/token-qr")
async def get_token_qr(request: Request, url: str = Query("", description="Override the backend URL embedded in the QR; defaults to this request's base URL"), current_user: User = Depends(get_current_user_from_token)):
    """Renders the Freja access token together with this server's base URL as a QR-code PNG.
    Requires administrator privileges to prevent unauthorized token extraction."""
    if not current_user.is_active or current_user.id != 1:
        raise HTTPException(status_code=403, detail="Åtkomst nekad: Endast administratören kan generera token-QR.")
    token = get_api_key("freja_access_token") or ""
    if not token:
        raise HTTPException(status_code=400, detail="No access token is configured yet.")
    try:
        import segno
    except ImportError:
        raise HTTPException(
            status_code=500,
            detail="QR generation requires the 'segno' package on the server (pip install segno).",
        )
    base_url = url.strip() or str(request.base_url)
    payload = build_token_qr_payload(base_url, token)
    buf = io.BytesIO()
    segno.make(payload, error="m").save(buf, kind="png", scale=6, border=2)
    return Response(content=buf.getvalue(), media_type="image/png")


@router.get("/api/system/db-status")
async def get_db_status_endpoint(_admin: User = Depends(require_admin)):
    from backend.database import get_db_info
    return get_db_info()


@router.post("/api/system/update")
async def update_from_github(current_user: User = Depends(get_current_user_from_token)):
    """Executes `git pull` from GitHub and restarts the server. Requires administrator privileges."""
    if not current_user.is_active or current_user.id != 1:
        raise HTTPException(status_code=403, detail="Åtkomst nekad: Endast administratören kan uppdatera systemet.")
    try:
        from backend.services.update_service import pull_and_schedule_restart

        add_system_log("INFO", "Starting update from GitHub (git pull)...")
        result = await pull_and_schedule_restart()

        if result.get("busy"):
            add_system_log("WARNING", result["log"])
            return {"status": "error", "message": result["log"], "log": result["log"]}

        if not result["ok"]:
            add_system_log("ERROR", f"Git pull failed: {result['log']}")
            return {
                "status": "error",
                "message": f"Git pull failed (exit code {result['exit_code']})",
                "log": result["log"]
            }

        add_system_log("INFO", f"Git pull completed: {result['log']}")
        add_system_log("INFO", "The server is restarting...")

        return {
            "status": "success",
            "message": "Update downloaded from GitHub. The server is restarting...",
            "log": result["log"]
        }
    except Exception as e:
        add_system_log("ERROR", f"Uppdateringsfel: {e}")
        raise internal_error("settings.update_from_github", e, 500, public_message="Update failed - see the server log.")


@router.get("/api/system/logs")
async def get_system_logs(current_user: User = Depends(get_current_user_from_token)):
    """Returns recent system logs for the admin terminal monitor."""
    if not current_user.is_active or current_user.id != 1:
        raise HTTPException(status_code=403, detail="Åtkomst nekad: Endast administratören har tillgång till systemloggar.")
    return {"logs": list(SYSTEM_LOGS)}

@router.delete("/api/system/logs")
async def clear_system_logs():
    """Disabled for compliance/security reasons."""
    raise HTTPException(
        status_code=403,
        detail="Log history deletion is disabled for compliance and security reasons."
    )


@router.get("/api/docs/{filename}")
async def serve_doc_report(filename: str):
    """Securely serves generated codebase audit reports from the docs directory."""
    # The old ".."/leading-slash string checks didn't cover a Windows drive-absolute
    # filename (e.g. "C:\\Users\\...\\keys.db") - FastAPI's {filename} path segment accepts
    # backslashes as ordinary characters, and os.path.join silently discards the base path
    # entirely once the second argument is itself absolute on Windows, so that request
    # served the real file at the absolute path, completely bypassing the docs sandbox.
    # Resolving to a real path and checking containment is the actual safe pattern.
    # Report names are plain file names: a backslash or drive colon is never legitimate, and
    # rejecting them up front blocks Windows drive-absolute paths on every host OS.
    if "\\" in filename or ":" in filename:
        logging.getLogger("freja").warning(f"[DOCS] Rejected doc filename with path separator or drive colon: {filename!r}")
        raise HTTPException(status_code=400, detail="Ogiltigt filnamn.")
    docs_root = os.path.realpath(os.path.join(PROJECT_ROOT, "docs"))
    report_path = os.path.realpath(os.path.join(docs_root, filename))
    if os.path.commonpath([report_path, docs_root]) != docs_root:
        raise HTTPException(status_code=400, detail="Ogiltigt filnamn.")

    if not os.path.exists(report_path):
        raise HTTPException(status_code=404, detail="The document was not found.")

    return FileResponse(report_path, media_type="text/markdown")


LAST_HEARTBEAT_TIME = 0.0
LAST_HEARTBEAT_INFO = ""
LAST_CLIENT_HOSTNAME = "Unknown"


@router.post("/api/client/heartbeat")
async def client_heartbeat(request: Request, _user: User = Depends(get_current_user_from_token)):
    """Periodic endpoint called by the Web HUD client to report activity."""
    global LAST_HEARTBEAT_TIME, LAST_HEARTBEAT_INFO, LAST_CLIENT_HOSTNAME
    import time
    if _user.id != 1:
        # Only the owner's HUD describes "the client" in Freja's system prompt; another
        # account must not rewrite the admin's host and OS (#48).
        return {"status": "ok"}
    LAST_HEARTBEAT_TIME = time.time()
    LAST_HEARTBEAT_INFO = request.headers.get("user-agent", "Unknown browser")
    
    # Try parsing hostname from request body and store in DB if valid. This value is later
    # spliced verbatim into the assistant's own system prompt (see gemini_proxy.py /
    # telegram_service.py), so an unvalidated client-supplied string here is an indirect
    # prompt-injection vector - restrict it to a short, plain hostname-shaped value instead
    # of trusting whatever the client sends.
    client_id = None
    ack_pfsense: list[str] = []
    ack_unifi: list[str] = []
    try:
        data = await request.json()
        if isinstance(data, dict):
            hostname = str(data.get("hostname", "")).strip()
            if hostname and hostname != "Unknown" and len(hostname) <= 64 and re.fullmatch(r"[A-Za-z0-9._-]+", hostname):
                LAST_CLIENT_HOSTNAME = hostname
                from backend.database import set_api_key
                set_api_key("freja_client_hostname", hostname)
            raw_cid = str(data.get("client_id") or "").strip()
            if raw_cid and len(raw_cid) <= 64 and re.fullmatch(r"[A-Za-z0-9._-]+", raw_cid):
                client_id = raw_cid
            if isinstance(data.get("ack_pfsense_alerts"), list):
                ack_pfsense = [str(x) for x in data["ack_pfsense_alerts"][:100]]
            if isinstance(data.get("ack_unifi_alerts"), list):
                ack_unifi = [str(x) for x in data["ack_unifi_alerts"][:100]]
    except Exception:
        pass

    # Parse and store client OS in DB if valid
    ua = LAST_HEARTBEAT_INFO or ""
    client_os = "Unknown"
    if "Windows" in ua:
        client_os = "Windows (likely Windows 11)"
    elif "Macintosh" in ua or "Mac OS X" in ua:
        client_os = "macOS"
    elif "Linux" in ua:
        client_os = "Linux"
    elif "Android" in ua:
        client_os = "Android"
    elif "iPhone" in ua or "iPad" in ua:
        client_os = "iOS"

    if client_os != "Unknown":
        from backend.database import set_api_key
        set_api_key("freja_client_os", client_os)

    from backend.services.pfsense_monitor import get_pending_alerts as get_pfsense_alerts
    from backend.services.unifi_monitor import get_pending_alerts as get_unifi_alerts
    return {
        "status": "ok",
        "pfsense_alerts": get_pfsense_alerts(client_id=client_id, ack_ids=ack_pfsense),
        "unifi_alerts": get_unifi_alerts(client_id=client_id, ack_ids=ack_unifi),
    }


def get_client_status():
    """Helper to retrieve active status of the client and the host computer name."""
    import time
    import socket
    import platform
    from backend.database import get_api_key
    active = (time.time() - LAST_HEARTBEAT_TIME) < 30.0
    
    client_hostname = get_api_key("freja_client_hostname") or LAST_CLIENT_HOSTNAME
    client_os = get_api_key("freja_client_os") or "Unknown"

    return {
        "active": active,
        "hostname": socket.gethostname(),
        "client_hostname": client_hostname,
        "system": platform.system(),
        "release": platform.release(),
        "client_os": client_os,
        "seconds_since_last": time.time() - LAST_HEARTBEAT_TIME if LAST_HEARTBEAT_TIME > 0 else None,
        "client_info": LAST_HEARTBEAT_INFO
    }


@router.get("/api/system/gemini-models")
async def get_gemini_models():
    """Fetches list of available Gemini models from the Google API if the API key is configured.
    Otherwise returns a fallback list of popular models.
    """
    import httpx
    from backend.services.http_client import shared_client
    from backend.services.gemini_client import get_gemini_api_key

    api_key = get_gemini_api_key()
    
    fallback_models = [
        {"id": "gemini-3.5-flash-lite", "name": "Gemini 3.5 Flash Lite"},
        {"id": "gemini-3.5-flash", "name": "Gemini 3.5 Flash"},
        {"id": "gemini-2.0-flash", "name": "Gemini 2.0 Flash"},
        {"id": "gemini-1.5-flash", "name": "Gemini 1.5 Flash"},
        {"id": "gemini-1.5-pro", "name": "Gemini 1.5 Pro"}
    ]

    if not api_key:
        return fallback_models

    url = "https://generativelanguage.googleapis.com/v1beta/models"
    try:
        async with shared_client() as client:
            resp = await client.get(url, headers={"x-goog-api-key": api_key}, timeout=5.0)
            if resp.status_code == 200:
                data = resp.json()
                models = data.get("models", [])
                result = []
                for m in models:
                    name = m.get("name", "")
                    if name.startswith("models/"):
                        model_id = name.split("models/")[1]
                    else:
                        model_id = name
                    
                    display_name = m.get("displayName", model_id)
                    methods = m.get("supportedGenerationMethods", [])
                    
                    if "generateContent" in methods:
                        result.append({"id": model_id, "name": display_name})
                
                if result:
                    # Sort so newest/important models are first
                    result.sort(key=lambda x: (
                        0 if "2.5-flash" in x["id"] else
                        1 if "2.5-pro" in x["id"] else
                        2 if "2.0-flash" in x["id"] else
                        3,
                        x["id"]
                    ))
                    return result
    except Exception as e:
        import logging
        logging.getLogger("freja").warning(f"Could not fetch models dynamically from Gemini API: {e}")
        
    return fallback_models


def _reject_unsafe_base_url(hostname: str):
    """SSRF guard: resolve the host and refuse link-local (cloud metadata), unspecified and
    multicast targets. Private LAN and loopback stay allowed because the model server is
    normally self-hosted on the LAN."""
    import ipaddress
    import socket
    try:
        infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror:
        raise HTTPException(status_code=400, detail="Ogiltig base_url. Värdnamnet kunde inte slås upp.")
    for info in infos:
        addr = ipaddress.ip_address(info[4][0].split("%")[0])
        if addr.is_link_local or addr.is_unspecified or addr.is_multicast or addr.is_reserved:
            raise HTTPException(status_code=400, detail="Otillåten nätverksadress för base_url.")


@router.get("/api/system/ollama-models")
async def get_ollama_models(request: Request, base_url: str = Query(None), current_user: User = Depends(get_current_user_from_token)):
    """Fetches list of available models installed on the configured Ollama server (or given base_url).
    Validates base_url against SSRF and requires administrator privileges when querying custom URLs."""
    import logging
    from urllib.parse import urlparse
    from backend.services.ollama_client import get_ollama_base_url, get_ollama_model
    from backend.services.http_client import shared_client

    if base_url:
        if not current_user.is_active or current_user.id != 1:
            raise HTTPException(status_code=403, detail="Anpassad base_url kräver administratörsbehörighet.")
        try:
            parsed = urlparse(base_url)
        except ValueError:
            raise HTTPException(status_code=400, detail="Ogiltig base_url.")
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise HTTPException(status_code=400, detail="Ogiltig base_url. Endast http:// och https:// tillåts.")
        _reject_unsafe_base_url(parsed.hostname)

    url = (base_url or get_ollama_base_url()).rstrip("/")
    current_model = get_ollama_model()
    fallback_models = [{"id": current_model, "name": current_model}]

    try:
        async with shared_client() as client:
            resp = await client.get(f"{url}/v1/models", timeout=5.0)
            if resp.status_code == 200:
                data = resp.json()
                models = data.get("models", []) if isinstance(data, dict) else []
                data_list = data.get("data", []) if isinstance(data, dict) else []
                names = set()
                for m in models:
                    if isinstance(m, dict):
                        name = m.get("name") or m.get("model") or m.get("id") or ""
                        if name:
                            names.add(name)
                for d in data_list:
                    if isinstance(d, dict):
                        name = d.get("id") or d.get("name") or ""
                        if name:
                            names.add(name)
                if names:
                    return [{"id": n, "name": n} for n in sorted(names)]
    except Exception as e:
        logging.getLogger("freja").warning(f"Could not fetch models from Llama/Ollama server at {url}: {e}")

    return fallback_models




