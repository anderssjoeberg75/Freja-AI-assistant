"""Global pytest configuration and fixtures for Freja test suite."""

import os
import tempfile

# Point the whole suite at a throwaway database BEFORE any backend module is imported.
# backend.config reads FREJA_DB_FILE at import time; without this the tests read and write the
# real keys.db - on Anders' machine that is the live Freja database (tokens, API keys, chat).
# A fresh database per run also makes results independent of whatever state keys.db is in.
_TEST_DB_DIR = tempfile.mkdtemp(prefix="freja-tests-")
os.environ["FREJA_DB_FILE"] = os.path.join(_TEST_DB_DIR, "keys.db")
os.environ.pop("DATABASE_URL", None)

import pytest  # noqa: E402
from backend.database import clear_api_key_cache, init_db  # noqa: E402
from backend.middleware.auth import reset_auth_lockout  # noqa: E402

# Tests that mount a single router (e.g. test_gemini_proxy.py) never import server.py, so make
# sure the schema exists for them too.
init_db()


@pytest.fixture(autouse=True)
def auto_reset_auth_lockout():
    """Automatically resets the in-memory rate-limiter and lockout state before and
    after every test so tests running against TestClient don't accumulate failed
    attempts against the shared 'testclient' host string."""
    reset_auth_lockout()
    yield
    reset_auth_lockout()


@pytest.fixture(autouse=True)
def auto_clear_api_key_cache():
    """get_api_key() caches values for 30 s. Tests that change keys directly in SQLite
    (e.g. test_ip_whitelisting deleting freja_allowed_ips) would otherwise leak a stale
    cached value into later tests - on a fresh CI database that left the IP whitelist
    active and turned ~46 unrelated tests into 403s."""
    clear_api_key_cache()
    yield
    clear_api_key_cache()
