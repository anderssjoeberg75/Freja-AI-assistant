"""Tests for UniFi Network Controller service and tools."""

import pytest


@pytest.mark.asyncio
async def test_unifi_query_actions_and_path_validation(monkeypatch):
    from backend.services.tool_registry import unifi as unifi_tools

    async def fake_request(method, path, **kwargs):
        return {"ok": True, "data": [{"method": method, "path": path}]}

    monkeypatch.setattr(unifi_tools.unifi_service, "request", fake_request)

    for action in ("system_status", "devices", "clients", "wlans", "networks", "alerts"):
        res = await unifi_tools.exec_unifi_query({"action": action})
        assert res["ok"] is True, f"action {action} failed: {res}"

    bad = await unifi_tools.exec_unifi_query({"action": "api_get", "endpoint": "/etc/passwd"})
    assert bad["ok"] is False

    good = await unifi_tools.exec_unifi_query({"action": "api_get", "endpoint": "/integration/v1/sites"})
    assert good["ok"] is True


@pytest.mark.asyncio
async def test_unifi_manage_safe_mode_and_mutations(monkeypatch):
    from backend.services.tool_registry import unifi as unifi_tools

    calls = []

    async def fake_request(method, path, **kwargs):
        calls.append((method, path, kwargs.get("json_body")))
        return {"ok": True, "data": {"rc": "ok"}}

    monkeypatch.setattr(unifi_tools.unifi_service, "request", fake_request)
    monkeypatch.setattr(unifi_tools.unifi_service, "is_safe_mode", lambda: True)
    monkeypatch.setattr(unifi_tools.unifi_service, "get_site", lambda: "default")

    # Dry-run preview when confirm=False
    preview = await unifi_tools.exec_unifi_manage({
        "action": "restart_device",
        "mac": "aa:bb:cc:dd:ee:ff",
        "confirm": False,
    })
    assert preview["ok"] is True
    assert preview["data"]["status"] == "confirmation_required"
    assert calls == []

    # Execute mutations with confirm=True
    r1 = await unifi_tools.exec_unifi_manage({"action": "restart_device", "mac": "aa:bb:cc:dd:ee:ff", "confirm": True})
    assert r1["ok"] is True
    r2 = await unifi_tools.exec_unifi_manage({"action": "adopt_device", "mac": "aa:bb:cc:dd:ee:ff", "confirm": True})
    assert r2["ok"] is True
    r3 = await unifi_tools.exec_unifi_manage({"action": "block_client", "mac": "11:22:33:44:55:66", "confirm": True})
    assert r3["ok"] is True
    r4 = await unifi_tools.exec_unifi_manage({
        "action": "api_request",
        "method": "PUT",
        "endpoint": "/api/s/default/rest/wlanconf/abc123",
        "payload": {"enabled": False},
        "confirm": True,
    })
    assert r4["ok"] is True

    assert [c[1] for c in calls] == [
        "/api/s/default/cmd/devmgr",
        "/api/s/default/cmd/devmgr",
        "/api/s/default/cmd/stamgr",
        "/api/s/default/rest/wlanconf/abc123",
    ]


def test_unifi_registered_in_registry_and_client():
    import os
    from backend.config import PROJECT_ROOT
    from backend.services.tool_registry import EXECUTOR_MAP

    assert "unifi_query" in EXECUTOR_MAP
    assert "unifi_manage" in EXECUTOR_MAP

    js_path = os.path.join(PROJECT_ROOT, "client", "gemini.js")
    with open(js_path, "r", encoding="utf-8") as f:
        src = f.read()
    assert "matchUniFi" in src
    assert "[DIRECTIVE: UNIFI NETWORK CONTROLLER]" in src
