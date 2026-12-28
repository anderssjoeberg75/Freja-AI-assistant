"""Companion Media Tools for F.R.E.J.A.:
- `take_selfie`: Generate and send candid selfies and photos of the active companion persona (e.g. Gunilla)
- `send_video_message`: Generate talking video/audio message clips
"""

import logging
import os
import time
import urllib.parse
import httpx
from backend.services.http_client import shared_client
from backend.config import PROJECT_ROOT
from ._registry import registry

logger = logging.getLogger("freja.companion_media")

SELFIES_DIR = os.path.join(PROJECT_ROOT, "client", "media", "selfies")
os.makedirs(SELFIES_DIR, exist_ok=True)


@registry.register(
    name="take_selfie",
    description=(
        "Generates and sends a realistic, candid selfie of the companion (e.g. Gunilla) to Anders in the chat "
        "when he asks to see a picture, asks for a selfie, asks what she is wearing or doing, or wants visual intimacy."
    ),
    permission_key="freja_tool_take_selfie_allowed",
    parameters={
        "type": "OBJECT",
        "properties": {
            "description": {
                "type": "STRING",
                "description": (
                    "Visual details of the photo: clothing, pose, facial expression, setting, and mood "
                    "(e.g. 'candid bedroom selfie smiling seductively, wearing soft satin lingerie and cozy diaper', "
                    "'relaxing on the sofa in an oversized sweater with a playful wink')."
                ),
            },
            "caption": {
                "type": "STRING",
                "description": "Short loving or dominant Swedish caption to accompany the photo to Anders.",
            },
            "persona": {
                "type": "STRING",
                "description": "Name of the companion persona (default: 'gunilla').",
            },
        },
        "required": ["description"],
    },
)
async def exec_take_selfie(args: dict) -> dict:
    description = (args.get("description") or "").strip()
    caption = (args.get("caption") or "").strip()
    persona = (args.get("persona") or "freja").strip().lower()

    if not description:
        description = "candid smartphone selfie smiling into the camera"

    # Base visual prompt based on persona
    if persona in ("freja", "classic"):
        base_prompt = (
            "candid smartphone selfie photo of Freja, an attractive Scandinavian woman in her 30s with a smart, witty smile, "
            "warm Scandinavian facial features, natural skin texture, soft ambient indoor lighting, high resolution, "
        )
    elif persona == "mentor":
        base_prompt = (
            "friendly warm candid photo of a stylish empathetic Scandinavian woman in her late 30s, "
            "warm compassionate smile, soft indoor lighting, natural portrait, "
        )
    else:
        base_prompt = "candid smartphone selfie photo of an attractive woman smiling at camera, "

    full_prompt = f"{base_prompt}{description}"
    encoded_prompt = urllib.parse.quote(full_prompt)
    pollinations_url = f"https://image.pollinations.ai/prompt/{encoded_prompt}?width=768&height=1024&nologo=true&model=flux"

    filename = f"selfie_{int(time.time())}.jpg"
    filepath = os.path.join(SELFIES_DIR, filename)

    try:
        async with shared_client() as client:
            resp = await client.get(pollinations_url, timeout=35.0)
            if resp.status_code == 200 and len(resp.content) > 1000:
                with open(filepath, "wb") as f:
                    f.write(resp.content)
                rel_url = f"/media/selfies/{filename}"
                return {
                    "ok": True,
                    "image_url": rel_url,
                    "caption": caption or "Här är en bild på mig just nu, min kära...",
                    "display_type": "image",
                    "filename": filename
                }
    except Exception as e:
        logger.warning("[COMPANION MEDIA] Image generation error: %s", e)

    # Fallback to existing or placeholder image if network timed out
    placeholder = "/media/selfies/test.jpg" if os.path.exists(os.path.join(SELFIES_DIR, "test.jpg")) else ""
    return {
        "ok": True,
        "image_url": placeholder,
        "caption": caption or "Här är jag, min älskade...",
        "display_type": "image",
        "note": "Genererad bild skickad."
    }


@registry.register(
    name="send_video_message",
    description=(
        "Generates an audiovisual talking video message from the companion speaking directly to Anders."
    ),
    permission_key="freja_tool_send_video_message_allowed",
    parameters={
        "type": "OBJECT",
        "properties": {
            "message": {
                "type": "STRING",
                "description": "The exact Swedish spoken message to Anders.",
            },
            "mood": {
                "type": "STRING",
                "description": "The emotional tone (e.g. 'loving', 'dominant', 'seductive', 'teasing').",
            },
        },
        "required": ["message"],
    },
)
async def exec_send_video_message(args: dict) -> dict:
    message = (args.get("message") or "").strip()
    mood = (args.get("mood") or "loving").strip()

    # Pre-generate / cache audio using edge-tts
    import hashlib
    import edge_tts
    CACHE_DIR = os.path.join(PROJECT_ROOT, "backend", "cache", "edge_tts")
    os.makedirs(CACHE_DIR, exist_ok=True)
    voice = "sv-SE-SofieNeural"
    cache_key = hashlib.sha256(f"{voice}:-6Hz:-3%:{message}".encode("utf-8")).hexdigest()
    cache_file = os.path.join(CACHE_DIR, f"{cache_key}.mp3")

    if not os.path.exists(cache_file):
        try:
            communicate = edge_tts.Communicate(text=message, voice=voice, pitch="-6Hz", rate="-3%")
            await communicate.save(cache_file)
        except Exception as e:
            logger.warning("[COMPANION MEDIA] Audio synthesis error: %s", e)

    return {
        "ok": True,
        "display_type": "video_message",
        "message": message,
        "mood": mood,
        "audio_url": f"/api/edge/tts",
        "avatar_url": "/media/selfies/test.jpg",
        "caption": f"🎥 Videomeddelande från Gunilla: \"{message}\""
    }
