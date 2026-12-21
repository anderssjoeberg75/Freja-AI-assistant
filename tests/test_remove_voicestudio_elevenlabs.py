"""Regression tests verifying VoiceStudio and ElevenLabs voice support are completely removed."""

from pathlib import Path
from fastapi.testclient import TestClient

from backend.config import PROJECT_ROOT
from server import app


def test_voicestudio_and_elevenlabs_route_modules_deleted():
    routes_dir = Path(PROJECT_ROOT) / "backend" / "routes"
    assert not (routes_dir / "voicestudio_proxy.py").exists()
    assert not (routes_dir / "elevenlabs_proxy.py").exists()


def test_voicestudio_and_elevenlabs_endpoints_return_404():
    from backend.database import get_api_key

    token = get_api_key("freja_access_token") or ""
    headers = {"X-Freja-Token": token}
    client = TestClient(app)
    assert client.get("/api/voicestudio/voices", headers=headers).status_code == 404
    assert client.post("/api/voicestudio/tts", json={"text": "hello"}, headers=headers).status_code == 404
    assert client.post("/api/elevenlabs/tts/voice123", json={"text": "hello"}, headers=headers).status_code == 404


def test_client_and_backend_have_no_voicestudio_or_elevenlabs_voice_code():
    checked_files = [
        "server.py",
        "backend/config.py",
        "backend/services/system_context.py",
        "client/index.html",
        "client/speech.js",
        "client/app.js",
        "client/js/ui-init.js",
        "client/js/ui-events.js",
        "client/js/personas/classic.js",
        "client/js/personas/mentor.js",
        "client/js/personas/tars.js",
    ]
    for rel in checked_files:
        content = (Path(PROJECT_ROOT) / rel).read_text(encoding="utf-8").lower()
        assert "voicestudio" not in content, f"Unexpected 'voicestudio' reference remaining in {rel}"
        assert "elevenlabs" not in content, f"Unexpected 'elevenlabs' reference remaining in {rel}"
        assert "freja_eleven" not in content, f"Unexpected 'freja_eleven' reference remaining in {rel}"


def test_speech_engine_uses_edge_tts_and_native_fallback():
    speech_src = (Path(PROJECT_ROOT) / "client" / "speech.js").read_text(encoding="utf-8")
    assert "/api/edge/tts" in speech_src
    assert "en-GB-SoniaNeural" in speech_src
    assert "en-GB-RyanNeural" in speech_src
    assert "speakNative" in speech_src
    assert "speakElevenLabs" not in speech_src
    assert "speakVoiceStudio" not in speech_src


def test_database_purges_removed_voice_keys():
    from backend import database

    database.set_api_key("freja_eleven_apikey", "legacy-eleven-key")
    database.set_api_key("voicestudio_api_key", "legacy-vs-key")
    database.set_api_key("voicestudio_base_url", "http://192.168.107.15:3900")

    database._purge_removed_voice_keys()

    assert database.get_api_key("freja_eleven_apikey") is None
    assert database.get_api_key("voicestudio_api_key") is None
    assert database.get_api_key("voicestudio_base_url") is None
