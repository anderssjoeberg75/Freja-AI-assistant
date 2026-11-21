"""VoiceStudio (OmniVoice) API secure proxy route."""

import hashlib
import os
import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from backend.services.http_client import shared_client
from backend.database import get_api_key
from backend.config import PROJECT_ROOT
from backend.models import User
from backend.routes.auth import require_admin

router = APIRouter()

CACHE_DIR = os.path.join(PROJECT_ROOT, "backend", "cache", "voicestudio")
os.makedirs(CACHE_DIR, exist_ok=True)
MAX_CACHE_FILES = 500


def _get_voicestudio_config():
    base_url = (get_api_key("voicestudio_base_url") or "http://192.168.107.15:3900").rstrip("/")
    api_key = get_api_key("voicestudio_api_key") or "w6CJEgu83sBt-h8bjzpCNmCw13Rtr-IQCye8YCAWAsQ"
    return base_url, api_key


@router.get("/api/voicestudio/voices")
async def get_voicestudio_voices(_admin: User = Depends(require_admin)):
    """Fetches profiles and voices available in VoiceStudio."""
    base_url, api_key = _get_voicestudio_config()
    headers = {"Authorization": f"Bearer {api_key}"}
    async with shared_client() as client:
        try:
            res = await client.get(f"{base_url}/profiles", headers=headers, timeout=5.0)
            profiles = res.json() if res.status_code == 200 else []
            return {"ok": True, "profiles": profiles}
        except Exception as e:
            return {"ok": False, "error": str(e), "profiles": []}


@router.post("/api/voicestudio/tts")
async def proxy_voicestudio_tts(request: Request, _admin: User = Depends(require_admin)):
    """Synthesizes speech using local VoiceStudio on 192.168.107.15:3900."""
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    text = (payload.get("text") or payload.get("input") or "").strip()
    voice = payload.get("voice") or "alloy"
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
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }
    tts_payload = {
        "input": text,
        "voice": voice,
        "model": "tts-1"
    }

    async with shared_client() as client:
        try:
            res = await client.post(f"{base_url}/v1/audio/speech", json=tts_payload, headers=headers, timeout=60.0)
            if res.status_code != 200:
                # Fallback to kittentts backend which is active and preloaded on VoiceStudio
                print(f"[VOICESTUDIO] tts-1 failed (status {res.status_code}), attempting fallback to kittentts engine...")
                fallback_payload = dict(tts_payload)
                fallback_payload["model"] = "kittentts"
                res = await client.post(f"{base_url}/v1/audio/speech", json=fallback_payload, headers=headers, timeout=60.0)
                if res.status_code != 200:
                    return Response(content=res.content, status_code=res.status_code, media_type="application/json")

            try:
                with open(cache_path, "wb") as f:
                    f.write(res.content)
            except Exception:
                pass

            return Response(content=res.content, status_code=200, media_type="audio/mpeg")
        except httpx.RequestError as e:
            raise HTTPException(status_code=500, detail=f"VoiceStudio connection failed: {e}")
