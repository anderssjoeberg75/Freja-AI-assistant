"""Tests verifying that GUI (Client HUD) and Backend run unified on the same server."""

from pathlib import Path
from fastapi.testclient import TestClient

from server import app
from backend.config import PROJECT_ROOT


client = TestClient(app)


def test_root_serves_client_hud():
    """GET / must serve the main Client HUD (client/index.html) directly."""
    resp = client.get("/")
    assert resp.status_code == 200
    assert "F.R.E.J.A. // Neural Interface" in resp.text
    assert 'id="freja-orb"' in resp.text


def test_admin_route_redirects_to_root():
    """GET /admin should redirect to / since admin settings are unified into the Client HUD."""
    resp = client.get("/admin", follow_redirects=False)
    assert resp.status_code in (301, 302, 307, 308)
    assert resp.headers.get("location") == "/"


def test_static_client_assets_served_at_root_and_client_prefix():
    """Static client assets must resolve both at root (/app.js) and legacy (/client/app.js)."""
    for path in ("/app.js", "/style.css", "/js/ui-init.js", "/js/ui-events.js", "/client/app.js"):
        resp = client.get(path)
        assert resp.status_code == 200, f"Expected 200 for {path}, got {resp.status_code}"


def test_separate_admin_html_removed():
    """The legacy separate backend/admin/admin.html file should no longer exist."""
    admin_html = Path(PROJECT_ROOT) / "backend" / "admin" / "admin.html"
    assert not admin_html.exists(), "backend/admin/admin.html should be removed after unification"


def test_client_hud_contains_unified_backend_settings():
    """client/index.html must include all backend & AI provider settings in #modal-settings."""
    index_html = (Path(PROJECT_ROOT) / "client" / "index.html").read_text(encoding="utf-8")
    required_ids = [
        "key-freja_llm_provider",
        "key-freja_ollama_base_url",
        "key-freja_ollama_model",
        "key-freja_ollama_num_ctx",
        "key-freja_ollama_keep_alive",
        "key-gemini_api_key",
        "key-freja_gemini_model",
        "key-elevenlabs_api_key",
        "key-mem0_api_key",
        "key-freja_allowed_ips",
        "key-freja_instagram_client_id",
        "key-freja_instagram_client_secret",
        "settings-tools-container",
        "val-llm-status",
        "val-db-status",
    ]
    for elem_id in required_ids:
        assert f'id="{elem_id}"' in index_html, f"Missing #{elem_id} in unified client/index.html"
    assert 'id="input-backend-url"' not in index_html, "Separate Backend API URL input should be removed"


def test_login_modals_and_pages_removed():
    """Login modals (#modal-user-auth, #modal-auth-login) and standalone login pages must be removed."""
    index_html = (Path(PROJECT_ROOT) / "client" / "index.html").read_text(encoding="utf-8")
    for removed_id in ("btn-user-auth", "modal-user-auth", "modal-auth-login"):
        assert f'id="{removed_id}"' not in index_html, f"Login element #{removed_id} should be removed from client/index.html"
    assert not (Path(PROJECT_ROOT) / "client" / "login.html").exists()
    assert not (Path(PROJECT_ROOT) / "client" / "register.html").exists()




def test_window_drag_module_served_and_loaded():
    """Panels and modals are draggable: the HUD must load client/js/window-drag.js."""
    resp = client.get("/js/window-drag.js")
    assert resp.status_code == 200
    assert "makeDraggable" in resp.text
    assert "js/window-drag.js" in client.get("/").text


def test_hand_control_module_served_and_wired():
    """Hand gesture control: module is served, loaded by the HUD and has its toggle."""
    resp = client.get("/js/hand-control.js")
    assert resp.status_code == 200
    assert "HandLandmarker" in resp.text
    html = client.get("/").text
    assert "js/hand-control.js" in html
    assert 'id="chk-hand-control"' in html


def test_hand_control_calibration_wired():
    """Hand control calibration: wizard code is served and its controls are in the HUD."""
    js = client.get("/js/hand-control.js").text
    assert "freja_hand_calibration" in js
    assert "computeCalibration" in js
    html = client.get("/").text
    for element_id in ("btn-hand-calibrate", "btn-hand-reset", "range-hand-speed"):
        assert f'id="{element_id}"' in html


def test_hand_control_ada_v2_features_wired():
    """Verify A.D.A. V2 hand control upgrades: magnetic snap, closed-fist drag, skeleton canvas, local model."""
    js = client.get("/js/hand-control.js").text
    assert "SNAP_THRESHOLD = 50" in js
    assert "UNSNAP_THRESHOLD = 100" in js
    assert "applyMagneticSnap" in js
    assert "isClosedFist" in js
    assert "drawHandSkeleton" in js
    assert "/models/hand_landmarker.task" in js

    html = client.get("/").text
    for element_id in ("hand-skeleton-canvas", "chk-hand-snap", "select-hand-mode"):
        assert f'id="{element_id}"' in html

    model_resp = client.get("/models/hand_landmarker.task")
    assert model_resp.status_code == 200
    assert len(model_resp.content) > 1_000_000

