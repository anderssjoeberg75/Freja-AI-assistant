"""Regression tests for the OAuth state-binding fix on Strava/Fitbit/Withings callbacks.

Before this fix, `/api/{strava,fitbit,withings}/callback` parsed a plain digit straight out
of the unauthenticated `state` query parameter and used it as the user_id to bind the
resulting refresh token to (via `set_api_key(..., user_id=user_id)`). Since these callbacks
must stay reachable without our own auth headers (the browser lands there directly from the
provider's redirect), that meant anyone who could reach the callback URL could overwrite any
existing user's stored OAuth credential just by choosing a different `state` digit.

The fix: `state` is now an opaque, single-use, server-issued nonce
(`backend/services/oauth_state.py`) bound to the user who requested it via a new
authenticated `GET /api/{provider}/oauth-state` endpoint. The callback only accepts a
`user_id` recovered from a nonce it itself issued.
"""

import pytest
from fastapi.testclient import TestClient
from server import app
from backend.database import get_api_key, get_db_session, init_db
from backend.models import User
from backend.services.oauth_state import generate_oauth_state, consume_oauth_state

client = TestClient(app)


@pytest.fixture
def auth_headers():
    token = get_api_key('freja_access_token') or "freja1234"
    return {"X-Freja-Token": token}


@pytest.fixture(autouse=True)
def setup_db():
    init_db()
    with get_db_session() as db:
        db.query(User).filter(User.email.in_(["oauthstate_victim@example.com", "oauthstate_attacker@example.com"])).delete(synchronize_session=False)
        db.commit()


# --- Unit tests: the nonce store itself ---

def test_generate_and_consume_state_roundtrip():
    state = generate_oauth_state(42)
    assert consume_oauth_state(state) == 42


def test_consume_state_is_single_use():
    state = generate_oauth_state(7)
    assert consume_oauth_state(state) == 7
    assert consume_oauth_state(state) is None, "a state nonce must not be usable twice"


def test_consume_unknown_state_returns_none():
    assert consume_oauth_state("this-was-never-issued") is None


def test_consume_empty_state_returns_none():
    assert consume_oauth_state("") is None
    assert consume_oauth_state(None) is None
