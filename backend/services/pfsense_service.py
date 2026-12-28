"""pfSense REST API v2 integration service for F.R.E.J.A.

Connects to the user's pfSense firewall (`pfSense-pkg-RESTAPI` v2) using an API key
stored in Settings (`keys.db`) or environment variables (`FREJA_PFSENSE_HOST` /
`PFSENSE_HOST`, `FREJA_PFSENSE_API_KEY` / `PFSENSE_API_KEY`).

No host or API key is shipped in the source.
"""

from __future__ import annotations

from collections import Counter
import logging
import os
import re
from typing import Any, Dict, List, Optional

import httpx

from backend.database import get_api_key
from backend.services.network_security import build_pinned_transport, resolve_tls_verify

logger = logging.getLogger("freja.pfsense")

HOST_SETTING = "freja_pfsense_host"
KEY_SETTING = "freja_pfsense_api_key"
VERIFY_SSL_SETTING = "freja_pfsense_verify_ssl"
CA_CERT_SETTING = "freja_pfsense_ca_cert"
CERT_SHA256_SETTING = "freja_pfsense_cert_sha256"
SAFE_MODE_SETTING = "freja_pfsense_safe_mode"

_FILTERLOG_PREFIX_RE = re.compile(r"filterlog\[\d+\]:\s*(.+)$")


def _setting(setting_name: str, env_names: tuple[str, ...], default: str = "") -> str:
    raw = get_api_key(setting_name)
    if raw is None or str(raw).strip() == "":
        for env_name in env_names:
            val = os.environ.get(env_name)
            if val is not None and val.strip() != "":
                return val.strip()
        return default
    return str(raw).strip()


def _setting_bool(setting_name: str, env_names: tuple[str, ...], default: bool) -> bool:
    raw = _setting(setting_name, env_names, "")
    if raw == "":
        return default
    return raw.lower() in {"1", "true", "yes", "on"}


def parse_filterlog_entry(entry: str | dict[str, Any]) -> dict[str, Any] | None:
    """Parse a raw pfSense filterlog line or REST API log dict into a normalized dict."""
    if isinstance(entry, dict):
        if isinstance(entry.get("text"), str) and not (entry.get("action") or entry.get("src") or entry.get("src_ip")):
            return parse_filterlog_entry(entry["text"])
        src_ip = entry.get("src") or entry.get("src_ip") or entry.get("source")
        dst_ip = entry.get("dst") or entry.get("dst_ip") or entry.get("destination")
        if not (entry.get("action") or src_ip or dst_ip):
            return None
        return {
            "action": str(entry.get("action", "unknown")).lower(),
            "direction": str(entry.get("dir") or entry.get("direction") or "unknown").lower(),
            "interface": str(entry.get("interface", "unknown")).lower(),
            "protocol": str(entry.get("protocol") or entry.get("proto") or "unknown").lower(),
            "src_ip": str(src_ip or ""),
            "dst_ip": str(dst_ip or ""),
            "src_port": str(entry.get("srcport") or entry.get("src_port") or ""),
            "dst_port": str(entry.get("dstport") or entry.get("dst_port") or ""),
        }

    if not isinstance(entry, str) or not entry.strip():
        return None

    match = _FILTERLOG_PREFIX_RE.search(entry)
    csv_part = match.group(1) if match else entry.strip()
    fields = csv_part.split(",")
    if len(fields) < 18:
        return None

    interface = fields[4].lower()
    action = fields[6].lower()
    direction = fields[7].lower()
    ip_version = fields[8]

    if ip_version == "4" and len(fields) >= 20:
        protocol = fields[16].lower()
        src_ip = fields[18]
        dst_ip = fields[19]
        src_port = fields[20] if len(fields) > 20 and protocol in {"tcp", "udp"} else ""
        dst_port = fields[21] if len(fields) > 21 and protocol in {"tcp", "udp"} else ""
    elif ip_version == "6" and len(fields) >= 17:
        protocol = fields[12].lower()
        src_ip = fields[15]
        dst_ip = fields[16]
        src_port = fields[17] if len(fields) > 17 and protocol in {"tcp", "udp"} else ""
        dst_port = fields[18] if len(fields) > 18 and protocol in {"tcp", "udp"} else ""
    else:
        return None

    return {
        "action": action,
        "direction": direction,
        "interface": interface,
        "protocol": protocol,
        "src_ip": src_ip,
        "dst_ip": dst_ip,
        "src_port": src_port,
        "dst_port": dst_port,
    }


def analyze_traffic_logs(entries: List[Any], top_n: int = 10) -> Dict[str, Any]:
    """Aggregate parsed pfSense filter logs into traffic statistics and findings."""
    actions: Counter[str] = Counter()
    protocols: Counter[str] = Counter()
    interfaces: Counter[str] = Counter()
    blocked_sources: Counter[str] = Counter()
    targeted_ports: Counter[tuple[str, str]] = Counter()
    parsed_count = 0

    for entry in entries:
        parsed = parse_filterlog_entry(entry)
        if not parsed:
            continue
        parsed_count += 1
        actions[parsed["action"]] += 1
        if parsed["protocol"]:
            protocols[parsed["protocol"]] += 1
        if parsed["interface"]:
            interfaces[parsed["interface"]] += 1
        if parsed["action"] in {"block", "reject"}:
            if parsed["src_ip"]:
                blocked_sources[parsed["src_ip"]] += 1
            if parsed["dst_port"]:
                targeted_ports[(parsed["dst_port"], parsed["protocol"])] += 1

    blocked_count = actions.get("block", 0) + actions.get("reject", 0)
    findings: List[str] = []
    if blocked_sources:
        top_ip, top_hits = blocked_sources.most_common(1)[0]
        if top_hits >= 10:
            findings.append(
                f"High block volume from {top_ip} ({top_hits} blocked packets) — possible scan or brute-force."
            )

    return {
        "total_entries": len(entries),
        "parsed_entries": parsed_count,
        "blocked_count": blocked_count,
        "actions": dict(actions),
        "protocols": dict(protocols),
        "interfaces": dict(interfaces),
        "top_blocked_source_ips": [
            {"ip": ip, "count": count} for ip, count in blocked_sources.most_common(top_n)
        ],
        "top_targeted_ports": [
            {"port": port, "protocol": proto, "count": count}
            for (port, proto), count in targeted_ports.most_common(top_n)
        ],
        "findings": findings,
    }


def _is_any_endpoint(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"any", "*", "0.0.0.0/0", "::/0"}
    if isinstance(value, dict):
        return bool(value.get("any")) or _is_any_endpoint(value.get("network") or value.get("address"))
    return False


def audit_firewall_rules(rules: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Audit pfSense firewall rules for common security misconfigurations."""
    findings: List[Dict[str, Any]] = []
    for rule in rules:
        rule_id = rule.get("id")
        descr = rule.get("descr") or ""
        if rule.get("disabled"):
            findings.append({"severity": "low", "rule_id": rule_id, "descr": descr, "issue": "Rule is disabled."})
            continue
        interfaces = [str(i).lower() for i in (rule.get("interface") or [])]
        rule_type = str(rule.get("type", "")).lower()
        is_wan = "wan" in interfaces
        if is_wan and rule_type == "pass" and _is_any_endpoint(rule.get("source")) and _is_any_endpoint(rule.get("destination")):
            findings.append({
                "severity": "high",
                "rule_id": rule_id,
                "descr": descr,
                "issue": "WAN pass rule allows traffic from any source to any destination.",
            })
        if is_wan and rule_type in {"block", "reject"} and not rule.get("log", False):
            findings.append({
                "severity": "low",
                "rule_id": rule_id,
                "descr": descr,
                "issue": "WAN block/reject rule has logging disabled.",
            })
    return {"total_rules": len(rules), "findings_count": len(findings), "findings": findings}


class PfSenseService:
    """Async client for pfSense REST API v2."""

    def get_host_and_key(self) -> tuple[str, str]:
        """Settings in keys.db win over environment variables."""
        host = (
            get_api_key(HOST_SETTING)
            or os.environ.get("FREJA_PFSENSE_HOST")
            or os.environ.get("PFSENSE_HOST")
            or ""
        )
        key = (
            get_api_key(KEY_SETTING)
            or os.environ.get("FREJA_PFSENSE_API_KEY")
            or os.environ.get("PFSENSE_API_KEY")
            or ""
        )
        return host.strip().rstrip("/"), key.strip()

    def is_verify_ssl(self) -> bool:
        return _setting_bool(VERIFY_SSL_SETTING, ("FREJA_PFSENSE_VERIFY_SSL", "PFSENSE_VERIFY_SSL"), default=True)

    def get_ca_cert(self) -> str:
        return _setting(CA_CERT_SETTING, ("FREJA_PFSENSE_CA_CERT", "PFSENSE_CA_CERT"), "")

    def get_cert_sha256(self) -> str:
        return _setting(CERT_SHA256_SETTING, ("FREJA_PFSENSE_CERT_SHA256", "PFSENSE_CERT_SHA256"), "")

    def is_safe_mode(self) -> bool:
        return _setting_bool(SAFE_MODE_SETTING, ("FREJA_PFSENSE_SAFE_MODE", "PFSENSE_SAFE_MODE"), default=True)

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Dict[str, Any]] = None,
        timeout: float = 15.0,
    ) -> Dict[str, Any]:
        host, api_key = self.get_host_and_key()
        if not host:
            return {"ok": False, "error": f"pfSense is not configured: set '{HOST_SETTING}' in Settings."}
        if not api_key:
            return {"ok": False, "error": f"No pfSense API key configured: set '{KEY_SETTING}' in Settings."}

        url = f"{host}{path}"
        headers = {"Accept": "application/json", "X-API-Key": api_key}

        ca_cert = self.get_ca_cert()
        cert_sha256 = self.get_cert_sha256()
        try:
            client_kwargs: Dict[str, Any] = {"timeout": timeout}
            if cert_sha256:
                client_kwargs["transport"] = build_pinned_transport(cert_sha256, ca_cert=ca_cert)
            else:
                client_kwargs["verify"] = resolve_tls_verify(self.is_verify_ssl(), ca_cert)
        except (FileNotFoundError, ValueError, OSError) as tls_exc:
            logger.error("[PFSENSE] TLS configuration error: %s", tls_exc)
            return {"ok": False, "error": f"pfSense TLS configuration error: {tls_exc}"}

        try:
            async with httpx.AsyncClient(**client_kwargs) as client:
                res = await client.request(method, url, params=params, json=json_body, headers=headers)
        except httpx.TimeoutException:
            logger.error(f"[PFSENSE] Request timed out calling {method} {path}")
            return {"ok": False, "error": f"pfSense request timed out after {timeout}s"}
        except Exception as exc:
            logger.error(f"[PFSENSE] Connection error calling {method} {path}: {exc}")
            return {"ok": False, "error": f"Could not reach pfSense at {host}: {exc}"}

        try:
            payload = res.json()
        except ValueError:
            payload = {"message": res.text}

        if res.status_code >= 400:
            if isinstance(payload, dict):
                detail = payload.get("message") or payload.get("status") or res.text[:200]
            else:
                detail = str(payload)[:200] if payload else res.text[:200]
            logger.warning(f"[PFSENSE] {method} {path} returned HTTP {res.status_code}: {detail}")
            return {"ok": False, "error": f"pfSense API returned HTTP {res.status_code}: {detail}"}

        if isinstance(payload, dict) and "data" in payload:
            return {"ok": True, "data": payload["data"]}
        return {"ok": True, "data": payload}


pfsense_service = PfSenseService()
