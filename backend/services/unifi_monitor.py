"""Background UniFi Network Controller monitor (polls every 60 seconds while Freja runs).

Checks UniFi devices (offline/disconnected, awaiting adoption, firmware upgrades, high load)
and unarchived alarms, deduplicates findings over a cooldown window, and queues actionable
alerts for the HUD heartbeat.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Dict, Iterable, List, Optional

from backend.services.monitor_alerts import (
    ALERT_COOLDOWN_SECONDS,
    MAX_PENDING_ALERTS,
    MAX_SEEN_ALERTS,
    MonitorAlertStore,
)
from backend.services.unifi_service import unifi_service

logger = logging.getLogger("freja.unifi_monitor")

POLL_INTERVAL_SECONDS = 60

_STORE = MonitorAlertStore(
    "uf",
    cooldown_seconds=ALERT_COOLDOWN_SECONDS,
    max_pending=MAX_PENDING_ALERTS,
    max_seen=MAX_SEEN_ALERTS,
)
_PENDING_ALERTS: List[Dict[str, Any]] = _STORE._pending
_SEEN_ALERTS: Dict[str, float] = _STORE._seen


def clear_monitor_state() -> None:
    """Reset queued alerts and cooldown history (used by tests)."""
    _STORE.clear()


def enqueue_alert(alert: Dict[str, Any]) -> None:
    _STORE.enqueue(alert)


def pop_pending_alerts() -> List[Dict[str, Any]]:
    return _STORE.pop_pending()


def get_pending_alerts(
    client_id: Optional[str] = None,
    ack_ids: Iterable[str] = (),
) -> List[Dict[str, Any]]:
    return _STORE.get_pending_for_client(client_id=client_id, ack_ids=ack_ids)


def detect_unifi_issues(
    devices: List[Dict[str, Any]],
    alarms: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Inspect UniFi devices and alarms for actionable issues."""
    findings: List[Dict[str, Any]] = []

    for dev in devices or []:
        if not isinstance(dev, dict):
            continue
        mac = str(dev.get("mac") or "").strip().lower()
        name = dev.get("name") or dev.get("model") or mac or "unknown-device"
        model = dev.get("model") or ""
        ip = dev.get("ip") or ""
        state = dev.get("state")
        adopted = dev.get("adopted", True)

        if not adopted or state == 2:
            findings.append({
                "id": f"unifi_adopt:{mac or name}",
                "severity": "medium",
                "summary": f"UniFi device '{name}' ({model}, {ip}) is awaiting adoption (MAC {mac}).",
                "suggested_actions": [
                    f"Adopt '{name}' ({mac}) via unifi_manage(action='adopt_device', mac='{mac}', confirm=True).",
                ],
                "details": {"mac": mac, "name": name, "ip": ip, "model": model},
            })
            continue

        if state is not None and state != 1:
            findings.append({
                "id": f"unifi_offline:{mac or name}",
                "severity": "high",
                "summary": f"UniFi device '{name}' ({model}, {ip}) is offline/disconnected (state={state}).",
                "suggested_actions": [
                    f"Check PoE power and ethernet uplink for '{name}' ({ip}).",
                    f"If unreachable or hung, restart '{name}' via unifi_manage(action='restart_device', mac='{mac}', confirm=True).",
                ],
                "details": {"mac": mac, "name": name, "ip": ip, "state": state},
            })

        if dev.get("upgradable"):
            cur = dev.get("version") or "unknown"
            nxt = dev.get("upgrade_to_firmware") or "latest"
            findings.append({
                "id": f"unifi_upgrade:{mac or name}:{nxt}",
                "severity": "low",
                "summary": f"Firmware update available for UniFi device '{name}': {cur} -> {nxt}.",
                "suggested_actions": [
                    f"Upgrade '{name}' via unifi_manage(action='upgrade_device', mac='{mac}', confirm=True).",
                ],
                "details": {"mac": mac, "name": name, "current": cur, "target": nxt},
            })

        stats = dev.get("system-stats") or {}
        try:
            cpu = float(stats.get("cpu") or 0)
            mem = float(stats.get("mem") or 0)
        except (TypeError, ValueError):
            cpu = mem = 0.0
        if cpu >= 85.0 or mem >= 90.0:
            findings.append({
                "id": f"unifi_load:{mac or name}",
                "severity": "medium",
                "summary": f"High resource usage on UniFi device '{name}' (CPU {cpu:.0f}%, RAM {mem:.0f}%).",
                "suggested_actions": [
                    f"Inspect clients/traffic on '{name}' or restart it via unifi_manage(action='restart_device', mac='{mac}', confirm=True).",
                ],
                "details": {"mac": mac, "name": name, "cpu": cpu, "mem": mem},
            })

    for alarm in alarms or []:
        if not isinstance(alarm, dict) or alarm.get("archived"):
            continue
        aid = str(alarm.get("_id") or alarm.get("id") or alarm.get("key") or "")
        msg = alarm.get("msg") or alarm.get("key") or "UniFi alarm triggered"
        if not aid:
            continue
        findings.append({
            "id": f"unifi_alarm:{aid}",
            "severity": "medium",
            "summary": f"UniFi alarm: {msg}",
            "suggested_actions": [
                "Inspect affected UniFi device/clients via unifi_query and archive or remediate the issue.",
            ],
            "details": alarm,
        })

    return findings


async def run_once() -> List[Dict[str, Any]]:
    """Run one poll cycle against UniFi Network Controller and queue new alerts."""
    user, pwd = unifi_service.get_credentials()
    if not (unifi_service.get_api_key() or (user and pwd)):
        return []

    site = unifi_service.get_site()
    dev_res = await unifi_service.request("GET", f"/api/s/{site}/stat/device")
    devices = dev_res.get("data") if dev_res.get("ok") and isinstance(dev_res.get("data"), list) else []

    alarm_res = await unifi_service.request("GET", f"/api/s/{site}/stat/alarm", params={"archived": "false"})
    alarms = alarm_res.get("data") if alarm_res.get("ok") and isinstance(alarm_res.get("data"), list) else []

    findings = detect_unifi_issues(devices, alarms=alarms)
    now = time.monotonic()
    _STORE.prune_seen(now)
    emitted: List[Dict[str, Any]] = []

    for f in findings:
        fid = f["id"]
        if not _STORE.should_emit(fid, now=now):
            continue
        alert = _STORE.enqueue({**f, "timestamp": int(time.time())}, now=now)
        emitted.append(alert)
        logger.warning("[UNIFI MONITOR] %s", f["summary"])

    return emitted


async def unifi_monitor_loop() -> None:
    """Poll UniFi Network Controller once per minute while Freja's server is running."""
    logger.info("[UNIFI MONITOR] Started (interval=%ds).", POLL_INTERVAL_SECONDS)
    while True:
        try:
            await run_once()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("[UNIFI MONITOR] Poll failed: %s", exc)
        await asyncio.sleep(POLL_INTERVAL_SECONDS)
