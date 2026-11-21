"""Global pytest configuration and fixtures for Freja test suite."""

import pytest
from backend.database import clear_api_key_cache
from backend.middleware.auth import reset_auth_lockout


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
