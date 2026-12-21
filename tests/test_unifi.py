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


@pytest.mark.asyncio
async def test_unifi_manage_rejects_path_traversal_and_bad_mac(monkeypatch):
    from backend.services.tool_registry import unifi as unifi_tools

    calls = []

    async def fake_request(method, path, **kwargs):
        calls.append((method, path))
        return {"ok": True, "data": {}}

    monkeypatch.setattr(unifi_tools.unifi_service, "request", fake_request)
    monkeypatch.setattr(unifi_tools.unifi_service, "is_safe_mode", lambda: False)
    monkeypatch.setattr(unifi_tools.unifi_service, "get_site", lambda: "default")

    bad_wlan = await unifi_tools.exec_unifi_manage(
        {"action": "set_wlan_enabled", "wlan_id": "x/../../../cmd/sitemgr", "enabled": True}
    )
    assert bad_wlan["ok"] is False
    for mac in ("aa:bb", "zz:bb:cc:dd:ee:ff", "aa:bb:cc:dd:ee:ff/../x"):
        res = await unifi_tools.exec_unifi_manage({"action": "block_client", "mac": mac})
        assert res["ok"] is False, mac
    for endpoint in ("/api/s/../status", "/api/s/default//x", "/api/s/default/%2e%2e/x", "/api/s/default/x?y=1"):
        res = await unifi_tools.exec_unifi_manage({"action": "api_request", "method": "POST", "endpoint": endpoint})
        assert res["ok"] is False, endpoint
    assert calls == []

    ok = await unifi_tools.exec_unifi_manage(
        {"action": "set_wlan_enabled", "wlan_id": "64b0c0ffee0000000000bb01", "enabled": False}
    )
    assert ok["ok"] is True
    norm = await unifi_tools.exec_unifi_manage({"action": "restart_device", "mac": "AA-BB-CC-DD-EE-FF"})
    assert norm["ok"] is True
    assert calls == [("PUT", "/api/s/default/rest/wlanconf/64b0c0ffee0000000000bb01"), ("POST", "/api/s/default/cmd/devmgr")]


@pytest.mark.asyncio
async def test_unifi_query_redacts_secrets(monkeypatch):
    from backend.services.tool_registry import unifi as unifi_tools

    async def fake_request(method, path, **kwargs):
        return {
            "ok": True,
            "data": [{"name": "Home", "x_passphrase": "correct horse", "radius": {"secret": "s"}, "enabled": True}],
        }

    monkeypatch.setattr(unifi_tools.unifi_service, "request", fake_request)
    res = await unifi_tools.exec_unifi_query({"action": "wlans"})
    assert "correct horse" not in str(res)
    assert res["data"][0]["x_passphrase"] == unifi_tools.REDACTED
    assert res["data"][0]["radius"]["secret"] == unifi_tools.REDACTED
    assert res["data"][0]["name"] == "Home" and res["data"][0]["enabled"] is True


@pytest.mark.asyncio
async def test_unifi_api_key_sent_on_classic_paths_without_account(monkeypatch):
    import httpx

    from backend.services.unifi_service import UniFiService

    seen = []

    def handler(request):
        seen.append(request.headers.get("x-api-key"))
        return httpx.Response(200, json={"data": []})

    real_client = httpx.AsyncClient

    def patched(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    svc = UniFiService()
    monkeypatch.setattr(httpx, "AsyncClient", patched)
    monkeypatch.setattr(svc, "get_host", lambda: "https://unifi.test")
    monkeypatch.setattr(svc, "get_api_key", lambda: "KEY")
    monkeypatch.setattr(svc, "get_credentials", lambda: ("", ""))
    res = await svc.request("GET", "/api/s/default/stat/sta")
    assert res["ok"] is True
    assert seen == ["KEY"]
