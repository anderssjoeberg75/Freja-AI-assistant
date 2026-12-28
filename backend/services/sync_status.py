"""In-memory status manager for asynchronous device synchronizations.

State is kept per user (#149): with registration enabled, a non-admin's Google sync used to
overwrite the one global entry (and persist `last_sync_*` as user 1), and any user could read
the admin's sync error text, which can include Google's error body.
"""

import datetime
import logging

logger = logging.getLogger("freja.sync_status")

PROVIDERS = ("google_calendar",)
OWNER_USER_ID = 1

_sync_data = {}  # user_id -> {provider -> {"state", "error", "last_sync"}}


def _entries_for(user_id: int) -> dict:
    return _sync_data.setdefault(
        int(user_id or OWNER_USER_ID),
        {p: {"state": "idle", "error": "", "last_sync": ""} for p in PROVIDERS},
    )


def set_sync_state(provider: str, state: str, error: str = "", user_id: int = OWNER_USER_ID):
    """Updates the state, error message, and timestamps for one user's provider sync job."""
    entries = _entries_for(user_id)
    if provider not in entries:
        return
    entry = entries[provider]
    entry["state"] = state
    entry["error"] = error
    if state == "success" or (state == "idle" and not error):
        now_dt = datetime.datetime.now()
        entry["last_sync"] = now_dt.strftime("%H:%M:%S")
        try:
            from backend.database import set_api_key
            set_api_key(f"last_sync_{provider}", now_dt.strftime("%Y-%m-%d %H:%M:%S"),
                        user_id=int(user_id or OWNER_USER_ID))
        except Exception as e:
            logger.warning("[sync_status] Failed to persist sync time for %s: %s", provider, e)


def get_sync_states(user_id: int = OWNER_USER_ID):
    """Returns the current state dictionary for one user's sync jobs."""
    entries = _entries_for(user_id)
    return {
        "states": {k: v["state"] for k, v in entries.items()},
        "errors": {k: v["error"] for k, v in entries.items()},
        "last_sync": {k: v["last_sync"] for k, v in entries.items()},
    }
