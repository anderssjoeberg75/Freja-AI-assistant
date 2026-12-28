import hashlib
import json
import logging
import threading
import time
import uuid
from fastapi import APIRouter, HTTPException, Request, BackgroundTasks, Depends
from backend.services.tool_registry import TOOL_DECLARATIONS, TOOL_PERMISSION_KEYS, execute_tool
from backend.database import get_api_key
from backend.routes.auth import get_current_user_from_token, require_admin
from backend.models import User
from backend.errors import internal_error

router = APIRouter()
logger = logging.getLogger("freja.tools")

# Global dict to store status and results of background tasks
TOOL_TASKS = {}

# Finished task entries older than this are pruned so TOOL_TASKS can't grow
# without bound over a long-running server session.
TOOL_TASK_MAX_AGE_SECONDS = 3600


def prune_old_tool_tasks():
    """Drops finished task entries older than TOOL_TASK_MAX_AGE_SECONDS."""
    cutoff = time.time() - TOOL_TASK_MAX_AGE_SECONDS
    for task_id in list(TOOL_TASKS.keys()):
        task = TOOL_TASKS.get(task_id) or {}
        if task.get("status") != "processing" and task.get("created", 0) < cutoff:
            del TOOL_TASKS[task_id]

# Short-lived, single-use "allow this call only" grants issued by the frontend's
# permission-gateway prompt (the "allow once" button). Keeps the authoritative
# permission check server-side instead of trusting a client-supplied flag, while still
# allowing one-off approvals that aren't persisted to the permanent allow-list.
# grant key -> (expires_at, user_id). A bare float value is treated as a grant for the owner.
ONE_TIME_GRANTS = {}
ONE_TIME_GRANT_TTL_SECONDS = 120
# Check-and-consume must be atomic, or two concurrent executions (HUD + Telegram, or two
# worker threads) could both spend the same single-use grant (#108).
_GRANTS_LOCK = threading.Lock()
OWNER_USER_ID = 1


def issue_one_time_grant(grant_key: str, user_id: int) -> None:
    """Stores a single-use grant bound to the user who approved it (#77)."""
    with _GRANTS_LOCK:
        now = time.time()
        for key, value in list(ONE_TIME_GRANTS.items()):
            expiry = value[0] if isinstance(value, tuple) else value
            if expiry < now:
                ONE_TIME_GRANTS.pop(key, None)
        ONE_TIME_GRANTS[grant_key] = (now + ONE_TIME_GRANT_TTL_SECONDS, user_id)


def is_tool_permanently_allowed(name: str) -> bool:
    """Checks the persisted (server-side) permission flag for a tool, set via Settings."""
    permission_key = TOOL_PERMISSION_KEYS.get(name)
    if not permission_key:
        # Fail closed. Every registered tool is supposed to declare a permission_key (the
        # invariant test_derived_structures_cover_every_tool enforces), so reaching this
        # branch means one was added without a gate. Returning True there silently granted
        # the tool blanket access - which is how update_trainer_workout, a tool that edits
        # the user's calendar, briefly became callable with no permission check at all.
        # Denying instead degrades to a confirmation prompt rather than a hole.
        logger.warning("[TOOLS] '%s' has no permission_key; denying by default.", name)
        return False
    try:
        value = get_api_key(permission_key)
        return bool(value and value.strip().lower() == "true")
    except Exception:
        return False


def consume_one_time_grant(grant_key: str, user_id: int = OWNER_USER_ID) -> bool:
    """Atomically checks for and consumes a valid, unexpired one-time grant for this key.

    The grant is only spent by the user it was issued to; another user's call leaves it in
    place and is refused (#77). The pop happens under a lock so it can be used once (#108)."""
    with _GRANTS_LOCK:
        value = ONE_TIME_GRANTS.get(grant_key)
        if value is None:
            return False
        expiry, owner = value if isinstance(value, tuple) else (value, OWNER_USER_ID)
        if owner != user_id:
            return False
        del ONE_TIME_GRANTS[grant_key]
    return time.time() <= expiry


def _is_git_push(name: str, args: dict) -> bool:
    """`git push` publishes to a remote and is hard to reverse, unlike the other
    codex_git_ops actions (status/log/clone/checkout/commit stay local). It must always
    be re-confirmed per call, even when the user has permanently allowed codex_git_ops."""
    action_val = (args or {}).get("action")
    action_str = str(action_val).strip().lower() if action_val is not None else ""
    return name == "codex_git_ops" and action_str == "push"


# Tools that run arbitrary commands on the user's computer. Like git push, every call needs a
# fresh one-time grant; "Allow always" never covers them.
ALWAYS_CONFIRM_TOOLS = {"run_powershell", "run_shell"}


def call_action(args: dict) -> str:
    """The risk-discriminating action of a call, read the same way everywhere (#120, #138).

    Tools declare either `action` or `action_type`, and some executors accept the other name
    as an alias. Grants, permission keys and executors must agree on one value, so callers
    first reject calls whose two fields disagree (see `has_conflicting_action`)."""
    args = args or {}
    value = args.get("action")
    if value is None or str(value).strip() == "":
        value = args.get("action_type")
    return str(value).strip().lower() if value is not None else ""


def has_conflicting_action(args: dict) -> bool:
    """True when a call carries both `action` and `action_type` with different values.

    Such a call let a model pass the permission check for one action (e.g. a permanently
    allowed manage_files read) while the executor ran the other (a write)."""
    if not isinstance(args, dict):
        return False
    a, b = args.get("action"), args.get("action_type")
    if a is None or b is None or str(a).strip() == "" or str(b).strip() == "":
        return False
    return str(a).strip().lower() != str(b).strip().lower()


# Actions that open/run something chosen by the model or send arbitrary controller/firewall
# API mutations: every call needs a fresh one-time grant bound to exact arguments, so
# "Allow always" never covers launching an arbitrary .exe or calling pfSense command_prompt
# (#119, #180).
PER_CALL_ACTIONS = {
    "run_windows_command": {"open_app"},
    "run_linux_command": {"open_app"},
    "desktop_action": {"type", "shortcut", "multi_edit"},
    "pfsense_manage": {"api_request"},
    "unifi_manage": {"api_request"},
}


def _requires_safe_mode_confirmation(name: str, args: dict = None) -> bool:
    """While pfSense/UniFi safe mode is on, mutating calls with confirm=True require a
    one-time owner approval bound to exact args so the model cannot self-confirm (#184)."""
    if name not in ("pfsense_manage", "unifi_manage"):
        return False
    if not bool((args or {}).get("confirm", False)):
        return False
    if name == "pfsense_manage":
        from backend.services.pfsense_service import pfsense_service
        return pfsense_service.is_safe_mode()
    from backend.services.unifi_service import unifi_service
    return unifi_service.is_safe_mode()


def requires_per_call_confirmation(name: str, args: dict = None) -> bool:
    if _is_git_push(name, args) or name in ALWAYS_CONFIRM_TOOLS:
        return True
    if call_action(args) in PER_CALL_ACTIONS.get(name, ()):
        return True
    return _requires_safe_mode_confirmation(name, args)


def _safe_tool_error(exc: BaseException) -> str:
    """Bounded, secret-scrubbed text for a failed background tool task."""
    try:
        from backend.services.codex_service import redact_secrets
        message = redact_secrets(str(exc))
    except Exception:
        message = ""
    return f"{type(exc).__name__}: {message[:300]}" if message else type(exc).__name__


def _args_digest(args: dict) -> str:
    """Stable digest of a call's arguments (same JSON object -> same digest)."""
    canonical = json.dumps(args or {}, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]


def _grant_key(name: str, args: dict) -> str:
    """Derives the ONE_TIME_GRANTS key for a tool call.

    Includes the risk-discriminating action, if the call has one (whichever of `action` /
    `action_type` the tool's schema uses), alongside the tool name - so a one-time grant
    issued for one action of a multi-action tool (e.g. `manage_google_calendar` action=list,
    or `run_windows_command` action_type=open_url) can't be reused within the grant's TTL to
    authorize a materially different and riskier action of the *same* tool (action=delete,
    action_type=run_cmd) that the user never actually saw or approved. Git push additionally
    keeps its own explicit branch for clarity, though it's now also covered by the rule below.
    """
    args = args or {}
    if requires_per_call_confirmation(name, args):
        # Per-call tools (PowerShell, git push) promise that the user approved THIS call.
        # Keying the grant by name alone let an approval for one command authorize any other
        # command of that tool within the TTL (a concurrent HUD/Telegram turn, or a second
        # call the model issued), so the grant is bound to a digest of the exact arguments.
        prefix = f"{name}:push" if _is_git_push(name, args) else name
        return f"{prefix}:{_args_digest(args)}"
    action = call_action(args)
    digest = _args_digest(args)
    if action:
        return f"{name}:{action}:{digest}"
    return f"{name}:{digest}"


# Actions whose permanent "Allow always" is stored per action instead of per tool (#21):
# allowing run_windows_command open_url once must not also permanently allow run_cmd.
# The tool-level setting still covers that tool's other actions.
# manage_files: allowing reads (list/read/exists/info) must not also allow writing, moving
# or deleting files; each changing action has its own key.
SEPARATELY_GATED_ACTIONS = {
    "run_windows_command": {"run_cmd"},
    "run_linux_command": {"run_cmd"},
    "manage_files": {"write", "append", "mkdir", "delete", "move", "copy"},
    "pfsense_query": {"api_get"},
    "unifi_query": {"api_get"},
}


def action_permission_key(name: str, args: dict = None):
    """Permission key for a separately gated action, else None."""
    action = call_action(args)
    if action and action in SEPARATELY_GATED_ACTIONS.get(name, ()):
        return f"freja_tool_{name}_{action}_allowed"
    return None


def is_call_permanently_allowed(name: str, args: dict = None) -> bool:
    """Permanent allow for this specific call: the action's own key for a separately gated
    action, the tool's key otherwise."""
    action_key = action_permission_key(name, args)
    if action_key:
        try:
            value = get_api_key(action_key)
            return bool(value and value.strip().lower() == "true")
        except Exception:
            return False
    return is_tool_permanently_allowed(name)


def is_tool_execution_authorized(name: str, args: dict = None, user_id: int = OWNER_USER_ID) -> bool:
    """Server-side authority for whether a tool call may run right now."""
    if args is not None and not isinstance(args, dict):
        logger.warning("[TOOLS] Refused '%s': arguments must be an object, got %s.", name, type(args).__name__)
        return False
    args = args or {}
    if has_conflicting_action(args):
        logger.warning(
            "[TOOLS] Refused '%s': 'action' and 'action_type' disagree (%r vs %r).",
            name,
            args.get("action"),
            args.get("action_type"),
        )
        return False
    grant_key = _grant_key(name, args)
    if requires_per_call_confirmation(name, args):
        # Never satisfied by the permanent allow-list; always needs a fresh one-time grant.
        return consume_one_time_grant(grant_key, user_id)
    if is_call_permanently_allowed(name, args):
        return True
    return consume_one_time_grant(grant_key, user_id)

async def run_tool_background(task_id: str, name: str, args: dict):
    try:
        logger.info("[Tool Background] Starting task %s for tool '%s'...", task_id, name)
        
        def progress_callback(current: int, total: int, stage: str):
            percent = int((current / total) * 100) if total > 0 else 0
            if task_id in TOOL_TASKS:
                TOOL_TASKS[task_id].update({
                    "progress": percent,
                    "current": current,
                    "total": total,
                    "stage": stage
                })

        result = await execute_tool(name, args, progress_callback=progress_callback)

        status = "success"
        if isinstance(result, dict) and result.get("status") == "cancelled":
            status = "cancelled"

        TOOL_TASKS[task_id] = {
            "status": status,
            "progress": 100,
            "result": result,
            "created": (TOOL_TASKS.get(task_id) or {}).get("created", time.time())
        }
        if status == "cancelled":
            logger.info("[Tool Background] Task %s ('%s') was cancelled.", task_id, name)
        else:
            logger.info("[Tool Background] Task %s ('%s') completed successfully.", task_id, name)
    except Exception as e:
        TOOL_TASKS[task_id] = {
            "status": "failed",
            "progress": 100,
            # Shown in the HUD and handed back to the model, so only the exception type and a
            # secret-scrubbed, bounded message (no tracebacks or paths beyond the message).
            "error": _safe_tool_error(e),
            "created": (TOOL_TASKS.get(task_id) or {}).get("created", time.time())
        }
        logger.error("[Tool Background] Task %s ('%s') failed: %s", task_id, name, e)

async def _json_object(request: Request) -> dict:
    """Request body as a JSON object; anything else is a 400, not a 500 (#147)."""
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="The request body must be valid JSON.")
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="The request body must be a JSON object.")
    return body


@router.get("/api/tools/declarations")
async def get_tools_declarations():
    """Returns the list of Gemini-compatible tool function declarations."""
    return TOOL_DECLARATIONS

@router.get("/api/tools/metadata")
async def get_tools_metadata():
    """Returns name -> permission key for every registered tool.

    The frontend's permission gateway used to carry its own hand-written copy of this
    map, so a tool present in the registry but forgotten there was rejected client-side
    with "Tool '<name>' not recognized" even though the backend could run it perfectly
    well. That is how get_trainer_workouts became
    unreachable from the web UI. Serving the map from the registry keeps the two in sync
    by construction.
    """
    return [
        {"name": name, "permission_key": key}
        for name, key in TOOL_PERMISSION_KEYS.items()
    ]

@router.post("/api/tools/execute")
async def post_execute_tool(request: Request, background_tasks: BackgroundTasks, _admin: User = Depends(require_admin)):
    """Starts a tool in the background and returns a task_id immediately."""
    try:
        body = await _json_object(request)
        name = body.get("name")
        args = body.get("args", {})
        
        if not name or not isinstance(name, str):
            raise HTTPException(status_code=400, detail="The tool name (name) is missing.")

        if not isinstance(args, dict):
            raise HTTPException(status_code=400, detail="'args' must be a JSON object.")

        if not is_tool_execution_authorized(name, args, user_id=_admin.id):
            raise HTTPException(
                status_code=403,
                detail=f"Permission is missing for the tool '{name}'. Approve it in Settings or via the permission prompt."
            )

        prune_old_tool_tasks()

        task_id = str(uuid.uuid4())
        TOOL_TASKS[task_id] = {
            "status": "processing",
            "progress": 0,
            "result": None,
            "created": time.time()
        }
        
        # Enqueue the background task
        background_tasks.add_task(run_tool_background, task_id, name, args)

        return {"task_id": task_id, "status": "processing"}
    except HTTPException:
        # Preserve intentional 400/403 responses; without this the generic handler
        # below would re-wrap them as 500 and the frontend's permission prompt
        # (which keys off a 403) would never trigger.
        raise
    except Exception as e:
        raise internal_error("tools.post_execute_tool", e, 500)

@router.get("/api/tools/status/{task_id}")
async def get_tool_status(task_id: str, _admin: User = Depends(require_admin)):
    """Returns the status and result/error of a background task."""
    task = TOOL_TASKS.get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found.")
    return task

@router.post("/api/tools/grant_once")
async def post_grant_once(request: Request, current_user: User = Depends(get_current_user_from_token)):
    """Issues a short-lived, single-use execution grant for one tool call.

    Called by the frontend's permission-gateway modal when the user clicks
    "allow once", so the following /api/tools/execute
    call is authorized server-side without persisting a permanent allow-list entry.
    """
    if not current_user.is_active or current_user.id != 1:
        raise HTTPException(status_code=403, detail="Endast administratören kan godkänna verktygskörning.")
    body = await _json_object(request)
    name = body.get("name")
    args = body.get("args", {})
    if not name or not isinstance(name, str):
        raise HTTPException(status_code=400, detail="The tool name (name) is missing.")
    if not isinstance(args, dict):
        raise HTTPException(status_code=400, detail="'args' must be a JSON object.")
    issue_one_time_grant(_grant_key(name, args), current_user.id)
    return {"status": "granted", "name": name, "expires_in": ONE_TIME_GRANT_TTL_SECONDS}

@router.post("/api/tools/cancel_download")
async def post_cancel_download(_admin: User = Depends(require_admin)):
    """Aborts/cancels any active learning task."""
    try:
        from backend.services.learning_service import cancel_learning
        cancel_learning()
        return {"status": "cancelled"}
    except Exception as e:
        logger.error("[Tools Route] Failed to call cancel_learning: %s", e)
        return {"status": "error", "error": "Could not cancel the learning task."}

