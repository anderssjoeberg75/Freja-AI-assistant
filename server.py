"""Freja FastAPI backend entry point.

Wiring order matters here and is easy to get wrong when debugging:

  1. `init_db()` runs at import time, before any router is registered, so every route can
     assume its tables exist.
  2. Middleware is applied bottom-up in Starlette: `FrejaAuthMiddleware` is added last and
     therefore runs FIRST, rejecting unauthenticated requests before CORS headers are added.
  3. Routers are then mounted, followed by the admin page at "/" and the client HUD at
     "/client". Static mounts come last so they never shadow an API route.
  4. `lifespan` starts the Telegram polling worker on boot and cancels it on shutdown.

Language convention for the whole project: all source text - comments, log lines, error
messages, tool descriptions and UI copy - is written in English. Freja nevertheless answers
the user in Swedish, which is enforced by the system prompts (see `client/gemini.js` and
`backend/services/telegram_service.py`), not by the language of the code.
"""

import mimetypes
import os
import uvicorn

# Windows' registry maps .mjs to text/plain, and browsers refuse to import an ES module served
# as text/plain - which broke the vendored MediaPipe bundle (client/vendor/...). Register the
# types the HUD's static assets need explicitly instead of trusting the OS table.
mimetypes.add_type("text/javascript", ".mjs")
mimetypes.add_type("application/wasm", ".wasm")
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("application/octet-stream", ".task")
from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from backend.config import PORT, PROJECT_ROOT
from backend.database import init_db
import asyncio
from backend.services.telegram_service import telegram_worker_loop

# Import routers
from backend.routes.settings import router as settings_router
from backend.routes.search import router as search_router
from backend.routes.gemini_proxy import router as gemini_router
from backend.routes.elevenlabs_proxy import router as elevenlabs_router
from backend.routes.mem0_proxy import router as mem0_router
from backend.routes.telegram import router as telegram_router
from backend.routes.chat import router as chat_router
from backend.routes.sync import router as sync_router
from backend.routes.google_calendar import router as google_calendar_router
from backend.routes.tools import router as tools_router
from backend.routes.learning import router as learning_router
from backend.routes.llm import router as llm_router
from backend.routes.auth import router as auth_router
from backend.routes.projects import router as projects_router
from backend.routes.web_agent import router as web_agent_router
from backend.routes.optics import router as optics_router
from backend.routes.voicestudio_proxy import router as voicestudio_router
from backend.routes.edge_tts_route import router as edge_tts_router

# Initialize the database schemas
init_db()

from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Owns the Telegram polling worker's lifetime.

    The worker takes a file lock (`.telegram_bot.lock`) so that when uvicorn runs with
    reload or multiple workers, only one process actually polls Telegram."""
    # uvicorn configures its loggers when the server starts, which drops handlers attached at
    # import time, so the HUD/security log capture of HTTP access lines is attached here (#49).
    import logging as _logging
    from backend.routes.settings import log_handler as _hud_log_handler
    _access_logger = _logging.getLogger("uvicorn.access")
    if _hud_log_handler not in _access_logger.handlers:
        _access_logger.addHandler(_hud_log_handler)

    # Startup: Initialize background workers (Telegram + 1-minute pfSense & UniFi monitors)
    from backend.services.pfsense_monitor import pfsense_monitor_loop
    from backend.services.unifi_monitor import unifi_monitor_loop
    task = asyncio.create_task(telegram_worker_loop())
    pfsense_task = asyncio.create_task(pfsense_monitor_loop())
    unifi_task = asyncio.create_task(unifi_monitor_loop())
    yield
    # Shutdown: Clean up background tasks
    for bg_task in (task, pfsense_task, unifi_task):
        bg_task.cancel()
        try:
            await bg_task
        except asyncio.CancelledError:
            pass
    # Dispose the shared outbound HTTP connection pool after awaiting cancelled tasks (Issue #24, #175).
    from backend.services.http_client import close_shared_client
    await close_shared_client()

enable_docs = os.environ.get("FREJA_ENABLE_DOCS", "").lower() in ("true", "1", "yes")

# Create FastAPI app
app = FastAPI(
    title="F.R.E.J.A. Neural Backend",
    description="FastAPI migration serving cybernetic health dashboard diagnostics and secure AI proxying.",
    version="2.0.0",
    docs_url="/docs" if enable_docs else None,
    redoc_url="/redoc" if enable_docs else None,
    openapi_url="/openapi.json" if enable_docs else None,
    lifespan=lifespan
)

# Register CORS Middleware.
#
# This used to be allow_origins=["*"], argued safe because allow_credentials is False and
# every protected route requires the X-Freja-Token header. The argument holds only while
# authentication is airtight: with "*" any page on the internet may READ an API response,
# so the moment a token check lapses, a contained auth bug becomes full credential
# disclosure (exactly what happened - see #55, and #19/#41).
#
# Loopback and private/LAN origins are matched by regex because they are the ones a
# self-hosted HUD actually uses (:5000 talking to :8000, or over the LAN) and no public
# web page can present them. Anything beyond that must be listed in the
# `freja_allowed_origins` setting; that list is read here at startup, so a change to it
# needs a restart to affect CORS.
from backend.origins import PRIVATE_ORIGIN_REGEX, configured_origins

try:
    _explicit_origins = configured_origins()
except Exception:
    _explicit_origins = []

app.add_middleware(
    CORSMiddleware,
    allow_origins=_explicit_origins,
    allow_origin_regex=PRIVATE_ORIGIN_REGEX,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Enable GZip compression for API JSON payloads and static JS/CSS assets >= 1 KB
app.add_middleware(GZipMiddleware, minimum_size=1000)

# Cache immutable static model weights (/models/*.task) in the browser to avoid re-fetching 11.5 MB on reload,
# and prevent stale caching of HTML/JS client assets
@app.middleware("http")
async def add_static_cache_headers(request: Request, call_next):
    response = await call_next(request)
    # The HUD must never be framed: a framed copy on any site gets the localhost bypass and
    # starts with Face Lock off (localStorage is partitioned), so clicks on "Allow always" or
    # Update could be tricked through an overlay (#146).
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
    if request.url.path.startswith("/models/"):
        response.headers.setdefault("Cache-Control", "public, max-age=86400")
    elif request.url.path.endswith(".js") or request.url.path.endswith(".html") or request.url.path == "/":
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return response

# Register Authentication Middleware. Added last, so it is the OUTERMOST middleware and runs
# before CORS on every request - see the note in the module docstring.
from backend.middleware.auth import FrejaAuthMiddleware
app.add_middleware(FrejaAuthMiddleware)


# Include API routers
app.include_router(settings_router)
app.include_router(search_router)
app.include_router(gemini_router)
app.include_router(elevenlabs_router)
app.include_router(mem0_router)
app.include_router(telegram_router)
app.include_router(chat_router)
app.include_router(sync_router)
app.include_router(google_calendar_router)
app.include_router(tools_router)
app.include_router(learning_router)
app.include_router(llm_router)
app.include_router(auth_router)
app.include_router(projects_router)
app.include_router(web_agent_router)
app.include_router(optics_router)
app.include_router(voicestudio_router)
app.include_router(edge_tts_router)

# Paths
CLIENT_DIR = os.path.join(PROJECT_ROOT, "client")

# Redirect legacy "/admin" route to "/" since GUI and backend settings are unified in the Client HUD
@app.get("/admin")
async def read_admin():
    return RedirectResponse(url="/")

# Catch-all for unknown /api/ routes so they return a proper 404 JSON response
# instead of falling through to the root StaticFiles mount (which returns 405 on POST/DELETE).
@app.api_route("/api/{rest_of_path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD"])
async def api_not_found(rest_of_path: str):
    raise HTTPException(status_code=404, detail="Not Found")

# Mount Client static files at "/client" (legacy path) and "/" (unified primary GUI + backend)
if os.path.exists(CLIENT_DIR):
    app.mount("/client", StaticFiles(directory=CLIENT_DIR, html=True), name="client_static_legacy")
    app.mount("/", StaticFiles(directory=CLIENT_DIR, html=True), name="client_static")

def run_server():
    """Start the Uvicorn ASGI server."""
    os.environ.setdefault("FREJA_ALLOW_LOCALHOST_BYPASS", "true")
    from backend.database import get_api_key
    active_token = get_api_key('freja_access_token')
    if active_token:
        masked_token = active_token[:4] + "..." + active_token[-4:] if len(active_token) > 8 else "..."
    else:
        masked_token = "Not Set"
    print("===========================================================")
    print(f"  F.R.E.J.A. Unified Neural Interface & Backend: http://localhost:{PORT}")
    print(f"  Active Access Token: {masked_token}")
    print("  API keys database & security active (FastAPI Unified Mode)")
    print("===========================================================")
    # Uvicorn auto-reload is opt-in via FREJA_RELOAD environment variable to avoid racing
    # against Git updates / system restart handlers during automated deployments.
    reload_enabled = os.environ.get("FREJA_RELOAD", "").lower() in ("true", "1", "yes")
    from backend.services.update_service import RESTARTED_ENV, wait_for_port_release
    if os.environ.pop(RESTARTED_ENV, None):
        # Started by schedule_restart(): the old process may still be shutting down.
        if not wait_for_port_release(PORT):
            print(f"[FREJA] Port {PORT} is still busy after a restart; trying anyway.")
    reload_dirs = [str(PROJECT_ROOT / "backend"), str(PROJECT_ROOT / "client")] if reload_enabled else None
    uvicorn.run("server:app", host="0.0.0.0", port=PORT, log_level="info", reload=reload_enabled, reload_dirs=reload_dirs)

if __name__ == "__main__":
    run_server()
