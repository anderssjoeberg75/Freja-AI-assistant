"""VoiceStudio (OmniVoice) API secure proxy route."""

import asyncio
import hashlib
import os
import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from backend.services.http_client import shared_client
from backend.database import get_api_key
from backend.config import PROJECT_ROOT
from backend.models import User
from backend.routes.auth import require_admin
from backend.errors import internal_error

import logging

logger = logging.getLogger(__name__)

router = APIRouter()

CACHE_DIR = os.path.join(PROJECT_ROOT, "backend", "cache", "voicestudio")
os.makedirs(CACHE_DIR, exist_ok=True)
MAX_CACHE_FILES = 500


_vs_lock = asyncio.Lock()


# SHA-256 of the VoiceStudio key that used to be hard-coded here as a fallback (#122). The key
# is public through git history; only its hash is kept, to warn an install still using it.
_LEAKED_VOICESTUDIO_KEY_SHA256 = "1025a966e1a2b7674a520d3b97e5c9b1a2947737de0e35a31e413a7589ab228e"
_warned = set()


def _warn_once(kind: str, message: str) -> None:
    if kind not in _warned:
        _warned.add(kind)
        logger.warning(message)


def _get_voicestudio_config():
    base_url = (get_api_key("voicestudio_base_url") or "http://192.168.107.15:3900").rstrip("/")
    api_key = (get_api_key("voicestudio_api_key") or "").strip()
    if not api_key:
        _warn_once("missing", "[VOICESTUDIO] No voicestudio_api_key is configured; calling VoiceStudio without "
                   "an API key. Save the key in Settings > Voice Synthesis if the server requires one.")
    elif hashlib.sha256(api_key.encode()).hexdigest() == _LEAKED_VOICESTUDIO_KEY_SHA256:
        _warn_once("leaked", "[VOICESTUDIO] voicestudio_api_key is the key that was committed to git and is "
                   "public. Rotate it on the VoiceStudio server and save the new key in Settings.")
    return base_url, api_key


def _auth_headers(api_key: str, **extra) -> dict:
    headers = dict(extra)
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def _evict_cache_if_needed() -> None:
    """Keeps at most MAX_CACHE_FILES clips, dropping the oldest (#127)."""
    try:
        entries = [os.path.join(CACHE_DIR, f) for f in os.listdir(CACHE_DIR) if f.endswith(".mp3")]
        if len(entries) <= MAX_CACHE_FILES:
            return
        entries.sort(key=lambda p: os.path.getmtime(p))
        for stale in entries[:len(entries) - MAX_CACHE_FILES]:
            try:
                os.remove(stale)
            except OSError:
                pass
    except Exception as exc:
        logger.warning("[VOICESTUDIO] Cache eviction failed: %s", exc)


@router.get("/api/voicestudio/voices")
async def get_voicestudio_voices(_admin: User = Depends(require_admin)):
    """Fetches profiles and voices available in VoiceStudio."""
    base_url, api_key = _get_voicestudio_config()
    headers = _auth_headers(api_key)
    async with shared_client() as client:
        try:
            res = await client.get(f"{base_url}/profiles", headers=headers, timeout=5.0)
            profiles = res.json() if res.status_code == 200 else []
            return {"ok": True, "profiles": profiles}
        except Exception as e:
            logger.warning("VoiceStudio profile fetch failed: %s", e)
            return {"ok": False, "error": "VoiceStudio is unreachable.", "profiles": []}


@router.post("/api/voicestudio/tts")
async def proxy_voicestudio_tts(request: Request, _admin: User = Depends(require_admin)):
    """Synthesizes speech using local VoiceStudio on 192.168.107.15:3900."""
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="The request body must be a JSON object.")
    text = payload.get("text") or payload.get("input") or ""
    voice = payload.get("voice") or "alloy"
    if not isinstance(text, str) or not isinstance(voice, str):
        raise HTTPException(status_code=400, detail="'text' and 'voice' must be strings.")
    text = text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Empty text provided.")

    # Cache check
    hash_input = f"voicestudio_{voice}_{text}".encode("utf-8")
    cache_key = hashlib.sha256(hash_input).hexdigest()
    cache_path = os.path.join(CACHE_DIR, f"{cache_key}.mp3")

    if os.path.exists(cache_path):
        try:
            with open(cache_path, "rb") as f:
                return Response(content=f.read(), media_type="audio/mpeg")
        except Exception:
            pass

    base_url, api_key = _get_voicestudio_config()
    headers = _auth_headers(api_key, **{"Content-Type": "application/json"})
    tts_payload = {
        "input": text,
        "voice": voice,
        "model": "tts-1"
    }

    async with _vs_lock:
        async with shared_client() as client:
            try:
                res = await client.post(f"{base_url}/v1/audio/speech", json=tts_payload, headers=headers, timeout=60.0)
                if res.status_code == 429:
                    # VoiceStudio GPU worker busy - wait 0.8s and retry once
                    await asyncio.sleep(0.8)
                    res = await client.post(f"{base_url}/v1/audio/speech", json=tts_payload, headers=headers, timeout=60.0)

                if res.status_code != 200:
                    return Response(content=res.content, status_code=res.status_code, media_type="application/json")

                try:
                    with open(cache_path, "wb") as f:
                        f.write(res.content)
                    _evict_cache_if_needed()
                except Exception:
                    pass

                return Response(content=res.content, status_code=200, media_type="audio/mpeg")
            except httpx.RequestError as e:
                raise internal_error("voicestudio_proxy.proxy_voicestudio_tts", e, 500, public_message="VoiceStudio connection failed.")
