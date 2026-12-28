"""Background pfSense firewall monitor (polls every 60 seconds while Freja runs).

Checks recent firewall logs and rules for suspicious activity (port scans, high-rate block
bursts, sensitive admin-port probes, and high-risk WAN rules), deduplicates findings over
a cooldown window, and queues actionable alerts for the HUD heartbeat.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
import logging
import time
from typing import Any, Dict, Iterable, List, Optional

from backend.services.monitor_alerts import (
    ALERT_COOLDOWN_SECONDS,
    MAX_PENDING_ALERTS,
    MAX_SEEN_ALERTS,
    MonitorAlertStore,
)
from backend.services.pfsense_service import (
    audit_firewall_rules,
    parse_filterlog_entry,
    pfsense_service,
)

logger = logging.getLogger("freja.pfsense_monitor")

POLL_INTERVAL_SECONDS = 60

_SENSITIVE_PORTS = {
    "22": "SSH",
    "23": "Telnet",
    "445": "SMB",
    "3389": "RDP",
    "5900": "VNC",
    "51820": "WireGuard",
}

_STORE = MonitorAlertStore(
    "pf",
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


def detect_suspicious_activity(
    log_entries: List[Any],
    rules: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Analyze firewall logs and rules for suspicious patterns."""
    findings: List[Dict[str, Any]] = []
    ports_by_src: Dict[str, set[str]] = defaultdict(set)
    blocks_by_src: Dict[str, int] = defaultdict(int)
    sensitive_hits: Dict[tuple[str, str], int] = defaultdict(int)

    for raw in log_entries or []:
        parsed = parse_filterlog_entry(raw)
        if not parsed or parsed.get("action") != "block":
            continue
        src = parsed.get("src_ip") or ""
        if not src:
            continue
        dst_port = str(parsed.get("dst_port") or "")
        blocks_by_src[src] += 1
        if dst_port:
            ports_by_src[src].add(dst_port)
            if dst_port in _SENSITIVE_PORTS:
                sensitive_hits[(src, dst_port)] += 1

    # 1. Port scan detection (>= 5 distinct destination ports blocked from one IP)
    for src, ports in sorted(ports_by_src.items()):
        if len(ports) >= 5:
            sample = ", ".join(sorted(ports)[:8])
            findings.append({
                "id": f"portscan:{src}",
                "severity": "high",
                "summary": f"Port scan detected from {src} ({len(ports)} distinct ports blocked: {sample}).",
                "suggested_actions": [
                    f"Block {src} explicitly on WAN (or add it to a block alias).",
                    "Review if any targeted ports are exposed on WAN.",
                ],
                "details": {"src_ip": src, "ports": sorted(ports)},
            })

    # 2. High-rate block burst (>= 15 blocks from one IP)
    for src, count in sorted(blocks_by_src.items()):
        if count >= 15 and len(ports_by_src.get(src, ())) < 5:
            findings.append({
                "id": f"burst:{src}",
                "severity": "medium",
                "summary": f"High volume of blocked traffic from {src} ({count} blocked packets recently).",
                "suggested_actions": [
                    f"Add {src} to a WAN block rule or rate-limit alias if traffic persists.",
                ],
                "details": {"src_ip": src, "count": count},
            })

    # 3. Repeated probes against sensitive admin/VPN ports
    for (src, port), count in sorted(sensitive_hits.items()):
        if count >= 3 and len(ports_by_src.get(src, ())) < 5:
            svc = _SENSITIVE_PORTS.get(port, port)
            findings.append({
                "id": f"sensitive:{src}:{port}",
                "severity": "medium",
                "summary": f"Repeated blocked {svc} (port {port}) probes from {src} ({count} attempts).",
                "suggested_actions": [
                    f"Block {src} on WAN or restrict {svc} access to trusted IPs/VPN only.",
                ],
                "details": {"src_ip": src, "port": port, "service": svc, "count": count},
            })

    # 4. High-severity rule audit findings
    if rules:
        audit = audit_firewall_rules(rules)
        for finding in audit.get("findings") or []:
            if finding.get("severity") == "high":
                rule_id = finding.get("rule_id")
                findings.append({
                    "id": f"rule_audit:{rule_id}",
                    "severity": "high",
                    "summary": f"Firewall rule risk (ID {rule_id}): {finding.get('issue')}",
                    "suggested_actions": [
                        f"Restrict or remove WAN rule ID {rule_id} using pfsense_manage.",
                    ],
                    "details": finding,
                })

    return findings


async def run_once() -> List[Dict[str, Any]]:
    """Run one poll cycle against pfSense and queue new deduplicated alerts."""
    host, api_key = pfsense_service.get_host_and_key()
    if not host or not api_key:
        return []

    log_res = await pfsense_service.request("GET", "/api/v2/status/logs/firewall", params={"limit": 100})
    entries = log_res.get("data") if log_res.get("ok") and isinstance(log_res.get("data"), list) else []

    rules_res = await pfsense_service.request("GET", "/api/v2/firewall/rules")
    rules = rules_res.get("data") if rules_res.get("ok") and isinstance(rules_res.get("data"), list) else []

    findings = detect_suspicious_activity(entries, rules=rules)
    now = time.monotonic()
    _STORE.prune_seen(now)
    emitted: List[Dict[str, Any]] = []

    for f in findings:
        fid = f["id"]
        if not _STORE.should_emit(fid, now=now):
            continue
        alert = _STORE.enqueue({**f, "timestamp": int(time.time())}, now=now)
        emitted.append(alert)
        logger.warning("[PFSENSE MONITOR] %s", f["summary"])

    return emitted


async def pfsense_monitor_loop() -> None:
    """Poll pfSense once per minute while Freja's server is running."""
    logger.info("[PFSENSE MONITOR] Started (interval=%ds).", POLL_INTERVAL_SECONDS)
    while True:
        try:
            await run_once()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("[PFSENSE MONITOR] Poll failed: %s", exc)
        await asyncio.sleep(POLL_INTERVAL_SECONDS)
