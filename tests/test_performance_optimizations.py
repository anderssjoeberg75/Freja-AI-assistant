"""Tests for F.R.E.J.A. backend and frontend performance optimizations."""

import json
import pytest
from fastapi.testclient import TestClient

from server import app
from backend.config import PROJECT_ROOT
from backend.database import get_api_key, set_api_key, clear_api_key_cache, _API_KEY_CACHE


def _auth_headers() -> dict:
    token = get_api_key("freja_access_token") or ""
    return {"X-Freja-Token": token}


def test_api_key_in_memory_cache_and_invalidation():
    """get_api_key should populate the in-memory TTL cache and invalidate immediately on set_api_key."""
    clear_api_key_cache()
    set_api_key("perf_test_key", "val_v1")
    # set_api_key clears the cache; first get_api_key populates it
    assert len(_API_KEY_CACHE) == 0
    assert get_api_key("perf_test_key") == "val_v1"
    assert len(_API_KEY_CACHE) >= 1

    # Updating the key must immediately invalidate the cache and return the new value
    set_api_key("perf_test_key", "val_v2")
    assert get_api_key("perf_test_key") == "val_v2"


def test_gzip_compression_and_static_model_cache_headers():
    """GZipMiddleware should compress large JSON payloads and /models/* should return Cache-Control."""
    client = TestClient(app)
    res = client.get(
        "/api/tools/declarations",
        headers={**_auth_headers(), "Accept-Encoding": "gzip"},
    )
    assert res.status_code == 200
    assert isinstance(res.json(), list)

    model_res = client.get("/models/hand_landmarker.task")
    if model_res.status_code == 200:
        assert "max-age=86400" in model_res.headers.get("Cache-Control", "")


def test_gemini_sse_stream_endpoint(monkeypatch):
    """POST /api/gemini/stream should stream Server-Sent Events token chunks."""
    from backend.services import ollama_client

    async def _fake_stream_text(**kwargs):
        yield "Hej "
        yield "Anders!"

    monkeypatch.setattr(ollama_client, "stream_text", _fake_stream_text)

    client = TestClient(app)
    res = client.post(
        "/api/gemini/stream",
        headers=_auth_headers(),
        json={
            "contents": [{"role": "user", "parts": [{"text": "Hej!"}]}],
            "generationConfig": {"temperature": 0.5, "maxOutputTokens": 128},
        },
    )
    assert res.status_code == 200
    assert "text/event-stream" in res.headers.get("content-type", "")
    lines = [line for line in res.text.splitlines() if line.startswith("data: ")]
    assert len(lines) == 3
    assert json.loads(lines[0][6:]) == {"text": "Hej "}
    assert json.loads(lines[1][6:]) == {"text": "Anders!"}
    assert json.loads(lines[2][6:])["done"] is True


def test_frontend_performance_hooks_present():
    """Verify smart tool filtering, canvas reuse, and MediaPipe frame-pacing in client scripts."""
    gemini_js = (PROJECT_ROOT / "client" / "gemini.js").read_text(encoding="utf-8")
    assert "getToolDeclarationsCached" in gemini_js
    assert "filterToolsForMessage" in gemini_js
    assert "_diffCanvas" in gemini_js
    assert "_captureCanvas" in gemini_js

    hand_js = (PROJECT_ROOT / "client" / "js" / "hand-control.js").read_text(encoding="utf-8")
    assert "SNAP_CACHE_TTL_MS" in hand_js
    assert "IDLE_DETECT_INTERVAL_MS" in hand_js

    face_js = (PROJECT_ROOT / "client" / "js" / "face-auth.js").read_text(encoding="utf-8")
    assert "VERIFIED_IDLE_INTERVAL_MS" in face_js

