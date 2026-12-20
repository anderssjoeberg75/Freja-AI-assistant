"""Tests for the 1-minute UniFi Network Controller monitor and proactive HUD alerts."""

import pytest


def test_detect_unifi_issues_offline_adoption_upgrade_and_alarms():
    from backend.services.unifi_monitor import detect_unifi_issues

    devices = [
        {"name": "ap01-kontor", "model": "U6-Pro", "ip": "192.168.10.2", "mac": "aa:bb:cc:dd:ee:01", "state": 0, "adopted": True},
        {"name": "sw-new", "model": "USW-Lite", "ip": "192.168.0.105", "mac": "aa:bb:cc:dd:ee:02", "state": 2, "adopted": False},
        {"name": "usw-pro", "model": "USW-Pro-48-PoE", "ip": "192.168.0.100", "mac": "aa:bb:cc:dd:ee:03", "state": 1, "adopted": True, "upgradable": True, "version": "7.0.50", "upgrade_to_firmware": "7.1.26"},
    ]
    alarms = [
        {"_id": "al-1", "archived": False, "key": "EVT_AP_RogueDetected", "msg": "Rogue AP detected on channel 6"},
        {"_id": "al-old", "archived": True, "key": "EVT_AP_Lost_Contact", "msg": "Old archived alarm"},
    ]

    findings = detect_unifi_issues(devices, alarms=alarms)
    ids = [f["id"] for f in findings]
    assert "unifi_offline:aa:bb:cc:dd:ee:01" in ids
    assert "unifi_adopt:aa:bb:cc:dd:ee:02" in ids
    assert "unifi_upgrade:aa:bb:cc:dd:ee:03:7.1.26" in ids
    assert "unifi_alarm:al-1" in ids
    assert "unifi_alarm:al-old" not in ids
    assert all(f["suggested_actions"] for f in findings)


@pytest.mark.asyncio
async def test_unifi_monitor_run_once_queues_and_deduplicates(monkeypatch):
    from backend.services import unifi_monitor

    unifi_monitor.clear_monitor_state()

    async def fake_request(method, path, **kwargs):
        if "stat/device" in path:
            return {
                "ok": True,
                "data": [
                    {"name": "ap01-kontor", "model": "U6-Pro", "ip": "192.168.10.2", "mac": "aa:bb:cc:dd:ee:01", "state": 0, "adopted": True}
                ],
            }
        if "stat/alarm" in path:
            return {"ok": True, "data": []}
        return {"ok": True, "data": []}

    monkeypatch.setattr(unifi_monitor.unifi_service, "get_credentials", lambda: ("admin", "admin"))
    monkeypatch.setattr(unifi_monitor.unifi_service, "get_api_key", lambda: "")
    monkeypatch.setattr(unifi_monitor.unifi_service, "get_site", lambda: "default")
    monkeypatch.setattr(unifi_monitor.unifi_service, "request", fake_request)

    first = await unifi_monitor.run_once()
    assert len(first) == 1
    drained = unifi_monitor.pop_pending_alerts()
    assert len(drained) == 1
    assert unifi_monitor.pop_pending_alerts() == []

    # Cooldown prevents duplicate alert on next 1-minute poll
    second = await unifi_monitor.run_once()
    assert second == []


def test_heartbeat_returns_pending_unifi_alerts(monkeypatch):
    from fastapi.testclient import TestClient
    from server import app
    from backend.middleware import auth as auth_mw
    from backend.routes import auth as auth_routes
    from backend.services import unifi_monitor

    unifi_monitor.clear_monitor_state()
    unifi_monitor.enqueue_alert({
        "id": "unifi-test-1",
        "severity": "high",
        "summary": "UniFi device ap01-kontor is offline.",
        "suggested_actions": ["Check PoE/cable or restart via unifi_manage."],
    })

    monkeypatch.setattr(auth_mw, "is_local_bypass", lambda req: True)
    admin = auth_routes.User(id=1, email="admin@freja.local", is_active=1)
    app.dependency_overrides[auth_routes.get_current_user_from_token] = lambda: admin

    try:
        client = TestClient(app)
        res = client.post("/api/client/heartbeat", json={"hostname": "TEST-PC"})
        assert res.status_code == 200
        body = res.json()
        assert len(body.get("unifi_alerts", [])) == 1
        assert body["unifi_alerts"][0]["id"] == "unifi-test-1"
    finally:
        app.dependency_overrides.clear()
        unifi_monitor.clear_monitor_state()
