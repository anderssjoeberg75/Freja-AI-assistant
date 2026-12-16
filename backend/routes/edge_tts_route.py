"""Microsoft Edge Neural TTS route for authentic, high-quality Swedish speech synthesis."""

import os
import hashlib
import edge_tts
from fastapi import APIRouter, HTTPException, Request, Response
from backend.config import PROJECT_ROOT
from backend.errors import internal_error

router = APIRouter()

CACHE_DIR = os.path.join(PROJECT_ROOT, "backend", "cache", "edge_tts")
os.makedirs(CACHE_DIR, exist_ok=True)
MAX_CACHE_FILES = 500


def _evict_cache_if_needed():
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
    except OSError:
        pass


@router.post("/api/edge/tts")
async def proxy_edge_tts(request: Request):
    """Synthesizes speech using Microsoft Edge Neural TTS (100% free, unlimited, native Swedish)."""
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    # Validate the shape first; a list body or a non-string field used to raise a 500 (#147).
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="The request body must be a JSON object.")
    text = payload.get("text") or payload.get("input") or ""
    voice = payload.get("voice") or "sv-SE-SofieNeural"
    pitch = payload.get("pitch") or "-6Hz"
    rate = payload.get("rate") or "-3%"
    if not all(isinstance(v, str) for v in (text, voice, pitch, rate)):
        raise HTTPException(status_code=400, detail="'text', 'voice', 'pitch' and 'rate' must be strings.")

    text = text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Empty text provided.")
    if voice.startswith("edge:"):
        voice = voice.replace("edge:", "", 1)

    # Cache check
    hash_input = f"edgetts_{voice}_{pitch}_{rate}_{text}".encode("utf-8")
    cache_key = hashlib.sha256(hash_input).hexdigest()
    cache_path = os.path.join(CACHE_DIR, f"{cache_key}.mp3")

    if os.path.exists(cache_path):
        try:
            with open(cache_path, "rb") as f:
                return Response(content=f.read(), media_type="audio/mpeg")
        except Exception:
            pass

    try:
        comm = edge_tts.Communicate(text, voice, pitch=pitch, rate=rate)
        audio_data = bytearray()
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                audio_data.extend(chunk["data"])

        if not audio_data:
            raise HTTPException(status_code=500, detail="No audio stream generated.")

        _evict_cache_if_needed()
        try:
            with open(cache_path, "wb") as f:
                f.write(audio_data)
        except Exception:
            pass

        return Response(content=bytes(audio_data), media_type="audio/mpeg")
    except Exception as e:
        raise internal_error("edge_tts_route.proxy_edge_tts", e, 500, public_message="Edge TTS synthesis error.")
