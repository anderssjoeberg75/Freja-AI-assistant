"""In-memory status manager for asynchronous device synchronizations."""

import datetime

_sync_data = {
    "google_calendar": {"state": "idle", "error": "", "last_sync": ""}
}

def set_sync_state(provider: str, state: str, error: str = ""):
    """Updates the state, error message, and timestamps for the given provider sync job."""
    if provider in _sync_data:
        entry = _sync_data[provider]
        entry["state"] = state
        entry["error"] = error
        if state == "success" or (state == "idle" and not error):
            now_dt = datetime.datetime.now()
            entry["last_sync"] = now_dt.strftime("%H:%M:%S")
            try:
                from backend.database import set_api_key
                set_api_key(f"last_sync_{provider}", now_dt.strftime("%Y-%m-%d %H:%M:%S"))
            except Exception as e:
                print(f"[sync_status] Failed to persist sync time for {provider}: {e}")

def get_sync_states():
    """Returns the current state dictionary for all sync jobs."""
    return {
        "states": {k: v["state"] for k, v in _sync_data.items()},
        "errors": {k: v["error"] for k, v in _sync_data.items()},
        "last_sync": {k: v["last_sync"] for k, v in _sync_data.items()}
    }
