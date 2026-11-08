"""Security hardening for the workspace / web-agent / optics features (T-117).

Covers: admin-only routers, no master token in the query string, project path
containment, and the web agent's SSRF guard.
"""

import asyncio

import pytest
from fastapi.testclient import TestClient

from server import app
from backend.database import get_api_key, get_db_session
from backend.models import User
from backend.routes.auth import create_access_token
from backend.services.project_service import ProjectManager
from backend.services.web_agent_service import assert_public_url


@pytest.fixture
def admin_headers():
    return {"X-Freja-Token": get_api_key("freja_access_token") or "test_admin_token"}


@pytest.fixture
def non_admin_headers():
    with get_db_session() as db:
        user2 = db.query(User).filter(User.id == 2).first()
        if not user2:
            db.add(User(id=2, email="user2@freja.local", password_hash="hash", name="User Two", is_active=1))
            db.commit()
    return {"Authorization": f"Bearer {create_access_token(user_id=2, email='user2@freja.local')}"}


@pytest.mark.parametrize("method,path", [
    ("get", "/api/optics/face-reference"),
    ("delete", "/api/optics/face-reference"),
    ("get", "/api/projects"),
    ("get", "/api/web-agent/state"),
])
def test_sensitive_routers_reject_non_admin(method, path, non_admin_headers):
    client = TestClient(app)
    resp = getattr(client, method)(path, headers=non_admin_headers)
    assert resp.status_code == 403


def test_sensitive_routers_allow_admin(admin_headers):
    client = TestClient(app)
    assert client.get("/api/projects", headers=admin_headers).status_code == 200
    assert client.get("/api/web-agent/state", headers=admin_headers).status_code == 200


def test_master_token_in_query_string_is_rejected(admin_headers):
    client = TestClient(app)
    token = admin_headers["X-Freja-Token"]
    assert client.get(f"/api/projects?token={token}").status_code == 401


def test_project_files_stay_inside_projects_dir(tmp_path):
    pm = ProjectManager(tmp_path)
    for name in ("../../evil.txt", "..\..\evil2", "/etc/passwd"):
        result = pm.save_project_file(name, "x", subfolder="../..")
        assert result["ok"]
        assert result["file"].startswith("notes/")
    escaped = [p for p in tmp_path.rglob("*") if p.is_file() and "projects" not in p.relative_to(tmp_path).parts]
    assert escaped == []


def test_listing_unknown_project_does_not_create_it(tmp_path):
    pm = ProjectManager(tmp_path)
    assert pm.list_project_files("does-not-exist") == []
    assert not (pm.projects_dir / "does-not-exist").exists()


@pytest.mark.parametrize("url", [
    "http://localhost:8888/api/keys",
    "http://127.0.0.1/",
    "http://[::1]/",
    "http://169.254.169.254/latest/meta-data",
    "http://192.168.1.1/",
    "http://10.0.0.5/",
    "http://0x7f000001/",
    "http://router.lan/",
    "file:///C:/Windows/win.ini",
])
def test_web_agent_blocks_internal_targets(url):
    with pytest.raises(ValueError):
        asyncio.run(assert_public_url(url))
