"""Tests for the 1-minute pfSense firewall monitor and proactive HUD alerts."""

import asyncio
import pytest


def test_detect_suspicious_port_scan_and_burst():
    from backend.services.pfsense_monitor import detect_suspicious_activity

    # Simulate a port scan from 203.0.113.50 hitting 6 distinct ports
    entries = [
        {"action": "block", "direction": "in", "interface": "wan", "protocol": "tcp",
         "src_ip": "203.0.113.50", "dst_ip": "192.0.2.1", "dst_port": str(p)}
        for p in (22, 23, 80, 443, 3389, 8080)
    ]
    findings = detect_suspicious_activity(entries)
    assert len(findings) >= 1
    assert any("203.0.113.50" in f["summary"] for f in findings)
    assert all(f["suggested_actions"] for f in findings)


def test_detect_suspicious_wan_any_to_any_rule():
    from backend.services.pfsense_monitor import detect_suspicious_activity

    rules = [
        {"id": 0, "interface": ["wan"], "type": "pass", "source": "any", "destination": "any", "descr": "wide open"},
    ]
    findings = detect_suspicious_activity([], rules=rules)
    assert len(findings) == 1
    assert findings[0]["severity"] == "high"
    assert "WAN" in findings[0]["summary"] or "wan" in findings[0]["summary"].lower()


@pytest.mark.asyncio
async def test_monitor_run_once_queues_and_deduplicates_alerts(monkeypatch):
    from backend.services import pfsense_monitor

    pfsense_monitor.clear_monitor_state()

    async def fake_request(method, path, **kwargs):
        if "logs/firewall" in path:
            return {
                "ok": True,
                "data": [
                    {"action": "block", "direction": "in", "interface": "wan", "protocol": "tcp",
                     "src_ip": "198.51.100.77", "dst_ip": "192.0.2.1", "dst_port": str(p)}
                    for p in (21, 22, 23, 25, 80, 443)
                ],
            }
        if "firewall/rules" in path:
            return {"ok": True, "data": []}
        return {"ok": True, "data": []}

    monkeypatch.setattr(pfsense_monitor.pfsense_service, "get_host_and_key", lambda: ("http://192.0.2.1", "test-key"))
    monkeypatch.setattr(pfsense_monitor.pfsense_service, "request", fake_request)

    new_alerts = await pfsense_monitor.run_once()
    assert len(new_alerts) >= 1
    drained = pfsense_monitor.pop_pending_alerts()
    assert len(drained) == len(new_alerts)
    assert pfsense_monitor.pop_pending_alerts() == []

    # Running again immediately should not re-alert for the same IP (cooldown)
    second_alerts = await pfsense_monitor.run_once()
    assert second_alerts == []


def test_heartbeat_returns_pending_pfsense_alerts(monkeypatch):
    from fastapi.testclient import TestClient
    from server import app
    from backend.middleware import auth as auth_mw
    from backend.routes import auth as auth_routes
    from backend.services import pfsense_monitor

    pfsense_monitor.clear_monitor_state()
    pfsense_monitor.enqueue_alert({
        "id": "test-1",
        "severity": "high",
        "summary": "Port scan detected from 203.0.113.50",
        "suggested_actions": ["Block 203.0.113.50 on WAN"],
    })

    monkeypatch.setattr(auth_mw, "is_local_bypass", lambda req: True)
    admin = auth_routes.User(id=1, email="admin@freja.local", is_active=1)
    app.dependency_overrides[auth_routes.get_current_user_from_token] = lambda: admin

    try:
        client = TestClient(app)
        res = client.post("/api/client/heartbeat", json={"hostname": "TEST-PC"})
        assert res.status_code == 200
        body = res.json()
        assert len(body.get("pfsense_alerts", [])) == 1
        assert body["pfsense_alerts"][0]["id"] == "test-1"
    finally:
        app.dependency_overrides.clear()
        pfsense_monitor.clear_monitor_state()
