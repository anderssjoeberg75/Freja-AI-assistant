"""Tests for F.R.E.J.A. Visual Web Agent, Voice Barge-In, Screen Share, Face Auth, and Project Workspaces:
- #3: Visual Playwright Browser Agent (`/api/web-agent/*`, `run_web_agent` tool, `#modal-web-agent`)
- #4: Full-Duplex Barge-In Voice Interrupt (`stopSpeaking`, `bargeInEnabled`, `#chk-barge-in`)
- #5: Live Screen Sharing & Desktop Capture (`screen:display`, `/api/optics/screen-snapshot`, `capture_screen`)
- #7: Biometric Face Recognition & Lock (`/models/face_landmarker.task`, `/api/optics/face-reference`, `js/face-auth.js`)
- #8: Project Workspaces (`/api/projects/*`, `manage_projects` tool, `#modal-projects`)
"""

import pytest
from fastapi.testclient import TestClient

from server import app
from backend.database import get_api_key
from backend.services.tool_registry import TOOL_DECLARATIONS, TOOL_PERMISSION_KEYS, execute_tool


client = TestClient(app)


def _auth_headers() -> dict:
    token = get_api_key("freja_access_token") or ""
    return {"X-Freja-Token": token}


def test_feature_8_project_workspaces_api_and_tool():
    """Verify creating, switching, saving files, reading context, and deleting project workspaces."""
    headers = _auth_headers()
    # 1. List initial projects
    res = client.get("/api/projects", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert "active_project" in data
    assert any(p["name"] == "default" for p in data["projects"])

    # 2. Create a new project via REST API
    create_res = client.post(
        "/api/projects/create",
        json={"name": "Test-Drone", "description": "Quadcopter frame project", "switch_to": True},
        headers=headers,
    )
    assert create_res.status_code == 200
    assert create_res.json()["active_project"] == "Test-Drone"

    # 3. Save a note file into the project workspace
    file_res = client.post(
        "/api/projects/files",
        json={"filename": "specs.md", "content": "Frame weight: 145g", "subfolder": "notes"},
        headers=headers,
    )
    assert file_res.status_code == 200
    assert file_res.json()["file"] == "notes/specs.md"

    # 4. Verify context tool via execute_tool
    import asyncio
    ctx_out = asyncio.run(execute_tool("manage_projects", {"action": "context", "name": "Test-Drone"}))
    assert ctx_out["ok"] is True
    assert "Frame weight: 145g" in ctx_out["context"]

    # 5. Clean up test project
    del_res = client.delete("/api/projects/Test-Drone", headers=headers)
    assert del_res.status_code == 200
    assert del_res.json()["active_project"] == "default"


def test_feature_3_visual_web_agent_wired():
    """Verify Visual Web Agent state API, tool registration, and HUD modal elements."""
    res = client.get("/api/web-agent/state", headers=_auth_headers())
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert "url" in body
    assert "logs" in body

    assert "run_web_agent" in TOOL_PERMISSION_KEYS
    html = client.get("/").text
    for elem_id in ("btn-web-agent", "modal-web-agent", "web-agent-viewport-img", "web-agent-task-input"):
        assert f'id="{elem_id}"' in html


def test_feature_4_barge_in_voice_interrupt_wired():
    """Verify Full-Duplex Barge-In voice interrupt support in speech.js and index.html."""
    speech_js = client.get("/speech.js").text
    assert "bargeInEnabled" in speech_js
    assert "stopSpeaking" in speech_js
    assert "voice-barge-in" in speech_js
    assert "this.recognition.interimResults = true" in speech_js

    html = client.get("/").text
    assert 'id="chk-barge-in"' in html


def test_feature_5_screen_sharing_and_capture_wired():
    """Verify Live Screen Share option in camera.js and backend /api/optics/screen-snapshot endpoint."""
    cam_js = client.get("/camera.js").text
    assert "screen:display" in cam_js
    assert "getDisplayMedia" in cam_js

    snap_res = client.get("/api/optics/screen-snapshot", headers=_auth_headers())
    assert snap_res.status_code == 200
    assert "ok" in snap_res.json()
    assert "capture_screen" in TOOL_PERMISSION_KEYS


def test_feature_7_biometric_face_auth_wired():
    """Verify local MediaPipe face_landmarker.task model, face-auth.js module, and reference storage API."""
    headers = _auth_headers()
    model_res = client.get("/models/face_landmarker.task")
    assert model_res.status_code == 200
    assert len(model_res.content) > 2_000_000

    face_js = client.get("/js/face-auth.js")
    assert face_js.status_code == 200
    assert "FaceLandmarker" in face_js.text
    assert "compareDescriptors" in face_js.text

    # Test saving and reading a face reference vector
    sample_vec = [0.12, -0.34, 0.56, 0.78, -0.11, 0.22]
    post_res = client.post(
        "/api/optics/face-reference",
        json={"label": "Anders", "vector": sample_vec, "threshold": 0.92},
        headers=headers,
    )
    assert post_res.status_code == 200
    assert post_res.json()["enrolled"] is True

    get_res = client.get("/api/optics/face-reference", headers=headers)
    assert get_res.status_code == 200
    assert get_res.json()["enrolled"] is True
    assert get_res.json()["vector"] == sample_vec

    # Clean up test reference
    del_res = client.delete("/api/optics/face-reference", headers=headers)
    assert del_res.status_code == 200
    assert del_res.json()["enrolled"] is False
