"""REST API routes for F.R.E.J.A. Neural Optics extensions:
- Live Desktop Screen Capture (`/api/optics/screen-snapshot`) via mss / PIL.ImageGrab
- Biometric Face Reference storage (`/api/optics/face-reference`) for MediaPipe Face Auth
"""

import base64
import io
import json
import time
from typing import List, Optional
from fastapi import APIRouter, Depends

from backend.routes.auth import require_admin
from pydantic import BaseModel

from backend.database import get_api_key, set_api_key

# Admin-only: screen capture, biometric data, workspace files and a remote-controlled
# browser are all sensitive. require_admin also rejects non-admin JWT users.
router = APIRouter(prefix="/api/optics", tags=["Optics"], dependencies=[Depends(require_admin)])

FACE_REF_DB_KEY = "freja_face_auth_reference"


def capture_desktop_jpeg_b64(max_width: int = 1280, quality: int = 78) -> dict:
    """Captures the primary desktop monitor as a compressed JPEG base64 string."""
    from PIL import Image

    img = None
    last_err = None

    # 1. Try mss first (fast, cross-platform, works in most desktop sessions)
    try:
        import mss
        mss_cls = getattr(mss, "MSS", mss.mss)
        with mss_cls() as sct:
            monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            raw = sct.grab(monitor)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    except Exception as e:
        last_err = e

    # 2. Fallback to PIL.ImageGrab
    if img is None:
        try:
            from PIL import ImageGrab
            img = ImageGrab.grab()
        except Exception as e:
            last_err = e

    if img is None:
        return {
            "ok": False,
            "error": f"Desktop screen capture unavailable in current session ({last_err}). Use browser 'Share Screen' stream instead.",
        }

    w, h = img.size
    if w > max_width:
        ratio = max_width / float(w)
        img = img.resize((max_width, int(h * ratio)), Image.Resampling.LANCZOS)
        w, h = img.size

    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=quality)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return {
        "ok": True,
        "width": w,
        "height": h,
        "timestamp": time.time(),
        "image_b64": b64,
    }


@router.get("/screen-snapshot")
async def get_screen_snapshot():
    """Captures a live JPEG snapshot of the host desktop screen."""
    return capture_desktop_jpeg_b64()


class FaceReferencePayload(BaseModel):
    label: str = "Anders"
    vector: List[float]
    threshold: float = 0.08


@router.get("/face-reference")
async def get_face_reference():
    """Returns the stored biometric face landmark vector if enrolled."""
    raw = get_api_key(FACE_REF_DB_KEY)
    if not raw:
        return {"enrolled": False, "label": "Anders", "vector": None, "threshold": 0.08}
    try:
        data = json.loads(raw)
        return {
            "enrolled": bool(data.get("vector")),
            "label": data.get("label", "Anders"),
            "vector": data.get("vector"),
            "threshold": data.get("threshold", 0.08),
            "enrolled_at": data.get("enrolled_at"),
        }
    except Exception:
        return {"enrolled": False, "label": "Anders", "vector": None, "threshold": 0.08}


@router.post("/face-reference")
async def save_face_reference(payload: FaceReferencePayload):
    """Stores the normalized 3D face landmark signature in the database."""
    record = {
        "label": payload.label or "Anders",
        "vector": payload.vector,
        "threshold": payload.threshold,
        "enrolled_at": time.time(),
    }
    set_api_key(FACE_REF_DB_KEY, json.dumps(record))
    return {"ok": True, "enrolled": True, "label": record["label"], "landmarks_count": len(payload.vector)}


@router.delete("/face-reference")
async def delete_face_reference():
    """Clears the enrolled biometric face signature."""
    set_api_key(FACE_REF_DB_KEY, "")
    return {"ok": True, "enrolled": False}
