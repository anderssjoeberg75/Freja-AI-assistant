"""UniFi Network Controller tools for F.R.E.J.A.:
- `unifi_query`: inspect status, devices (APs/switches), clients, WLANs, networks/VLANs,
  alarms, or any `/integration/v1/...` or `/api/s/{site}/...` GET endpoint.
- `unifi_manage`: adopt/restart/upgrade/locate devices, block/unblock/reconnect clients,
  enable/disable WLANs, or run any `api_request` (ask-first + safe-mode dry-run unless `confirm=True`).
"""

import re
from typing import Any, Dict, Literal, Optional

from pydantic import BaseModel, Field

from ._registry import registry
from backend.services.unifi_service import unifi_service


_SAFE_PATH_RE = re.compile(r"^/[A-Za-z0-9/_\-.:]+$")
_MAC_RE = re.compile(r"^[0-9a-f]{2}([:-]?)[0-9a-f]{2}(?:\1[0-9a-f]{2}){4}$")
_OBJECT_ID_RE = re.compile(r"^[0-9a-fA-F]{24}$")
# UniFi prefixes private fields with "x_" (x_passphrase, x_password, x_secret, x_authkey, ...).
_SECRET_KEY_RE = re.compile(
    r"^x_|(^|_)pass(word|phrase)?$|passphrase|secret|psk|private_?key|token|authkey|(^|_)key$",
    re.IGNORECASE,
)
_NOT_SECRET_KEYS = {"wpa_psk_radius", "x_has_ssh_hostkey"}
REDACTED = "***redacted***"


def _is_allowed_unifi_path(endpoint: str) -> bool:
    """Only the Integration API and the site-scoped classic API, with no traversal or query tricks."""
    if not (endpoint.startswith("/integration/v1/") or endpoint.startswith("/api/s/")):
        return False
    if not _SAFE_PATH_RE.match(endpoint) or "//" in endpoint:
        return False
    return all(seg not in (".", "..") for seg in endpoint.split("/"))


def _normalize_mac(value: Any) -> Optional[str]:
    """Return the MAC as aa:bb:cc:dd:ee:ff, or None when it is not a MAC address."""
    mac = str(value or "").strip().lower()
    if not _MAC_RE.match(mac):
        return None
    digits = re.sub(r"[^0-9a-f]", "", mac)
    return ":".join(digits[i : i + 2] for i in range(0, 12, 2))


def _redact(value: Any) -> Any:
    """Replace secrets (Wi-Fi passphrases, RADIUS/VPN secrets, SSH passwords, keys) before they reach the LLM."""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if (
                isinstance(k, str)
                and k not in _NOT_SECRET_KEYS
                and _SECRET_KEY_RE.search(k)
                and not isinstance(v, (bool, dict, list))
            ):
                out[k] = REDACTED if v not in (None, "") else v
            else:
                out[k] = _redact(v)
        return out
    if isinstance(value, list):
        return [_redact(v) for v in value]
    return value


class UniFiQueryArgs(BaseModel):
    action: Literal[
        "system_status",
        "devices",
        "clients",
        "wlans",
        "networks",
        "alerts",
        "api_get",
    ] = Field(
        description=(
            "What to inspect on UniFi Network Controller: 'system_status' (controller & site health), "
            "'devices' (APs, switches, gateways), 'clients' (active wired/wireless clients), "
            "'wlans' (Wi-Fi SSIDs), 'networks' (VLANs/subnets), 'alerts' (recent alarms), "
            "'api_get' (query any GET path starting with '/integration/v1/' or '/api/s/')."
        )
    )
    endpoint: Optional[str] = Field(default=None, description="api_get: UniFi path (e.g. '/integration/v1/sites').")
    params: Optional[Dict[str, Any]] = Field(default=None, description="api_get: optional query parameters.")


@registry.register(
    name="unifi_query",
    description=(
        "Query the UniFi Network Controller: controller health, access points and switches, "
        "connected clients, Wi-Fi SSIDs, VLAN networks, alarms, or any UniFi API GET endpoint."
    ),
    permission_key="freja_tool_unifi_query_allowed",
    args_schema=UniFiQueryArgs,
)
async def exec_unifi_query(args: dict) -> dict:
    res = await _unifi_query_raw(args)
    if isinstance(res, dict) and res.get("ok"):
        return {**res, "data": _redact(res.get("data"))}
    return res


async def _unifi_query_raw(args: dict) -> dict:
    action = args.get("action")
    site = unifi_service.get_site()

    if action == "system_status":
        status_res = await unifi_service.request("GET", "/status")
        health_res = await unifi_service.request("GET", f"/api/s/{site}/stat/health")
        if not status_res.get("ok") and not health_res.get("ok"):
            return health_res
        return {
            "ok": True,
            "data": {
                "controller": status_res.get("data") if status_res.get("ok") else {"error": status_res.get("error")},
                "health": health_res.get("data") if health_res.get("ok") else {"error": health_res.get("error")},
            },
        }

    if action == "devices":
        res = await unifi_service.request("GET", f"/api/s/{site}/stat/device")
        if not res.get("ok") and unifi_service.get_api_key():
            return await unifi_service.request("GET", "/integration/v1/sites")
        return res

    if action == "clients":
        return await unifi_service.request("GET", f"/api/s/{site}/stat/sta")

    if action == "wlans":
        return await unifi_service.request("GET", f"/api/s/{site}/rest/wlanconf")

    if action == "networks":
        return await unifi_service.request("GET", f"/api/s/{site}/rest/networkconf")

    if action == "alerts":
        return await unifi_service.request("GET", f"/api/s/{site}/stat/alarm")

    if action == "api_get":
        endpoint = str(args.get("endpoint") or "").strip()
        if not _is_allowed_unifi_path(endpoint):
            return {
                "ok": False,
                "error": (
                    "'api_get' requires a path starting with '/integration/v1/' or '/api/s/' without "
                    "'..', '//', '%', '?' or '#'. Pass query parameters in params."
                ),
            }
        params = args.get("params") if isinstance(args.get("params"), dict) else None
        return await unifi_service.request("GET", endpoint, params=params)

    return {
        "ok": False,
        "error": f"Unknown action '{action}'. Use one of: system_status, devices, clients, wlans, networks, alerts, api_get.",
    }


class UniFiManageArgs(BaseModel):
    action: Literal[
        "adopt_device",
        "restart_device",
        "upgrade_device",
        "locate_device",
        "block_client",
        "unblock_client",
        "reconnect_client",
        "set_wlan_enabled",
        "api_request",
    ] = Field(
        description=(
            "Mutation to perform on UniFi Network Controller. Ask the user before making configuration "
            "changes; once the user confirms, call with confirm=true to execute."
        )
    )
    mac: Optional[str] = Field(default=None, description="Device or client MAC address.")
    wlan_id: Optional[str] = Field(default=None, description="set_wlan_enabled: WLAN config ID.")
    enabled: Optional[bool] = Field(default=None, description="locate_device / set_wlan_enabled: true or false.")
    method: Optional[str] = Field(default=None, description="api_request: POST, PUT, PATCH, or DELETE.")
    endpoint: Optional[str] = Field(default=None, description="api_request: path starting with '/integration/v1/' or '/api/s/'.")
    payload: Optional[Dict[str, Any]] = Field(default=None, description="api_request: JSON body.")
    params: Optional[Dict[str, Any]] = Field(default=None, description="api_request: query parameters.")
    confirm: Optional[bool] = Field(default=False, description="Set true after user confirmation to execute.")


def _safe_mode_preview(action: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "ok": True,
        "data": {
            "status": "confirmation_required",
            "action": action,
            "preview": payload,
            "message": f"Safe mode is enabled. Ask the user to confirm, then re-run '{action}' with confirm=true.",
        },
    }


@registry.register(
    name="unifi_manage",
    description=(
        "Manage UniFi Network Controller (adopt/restart/upgrade/locate APs & switches, "
        "block/unblock/reconnect clients, toggle Wi-Fi SSIDs, or execute any 'api_request'). "
        "Ask the user before changing configuration; once the user confirms, call with confirm=true to execute."
    ),
    permission_key="freja_tool_unifi_manage_allowed",
    args_schema=UniFiManageArgs,
)
async def exec_unifi_manage(args: dict) -> dict:
    action = args.get("action")
    confirm = bool(args.get("confirm", False))
    safe_mode = unifi_service.is_safe_mode()
    site = unifi_service.get_site()

    dev_cmds = {
        "adopt_device": "adopt",
        "restart_device": "restart",
        "upgrade_device": "upgrade",
    }
    if action in dev_cmds:
        mac = _normalize_mac(args.get("mac"))
        if not mac:
            return {"ok": False, "error": f"'{action}' needs a valid MAC address in mac."}
        body = {"cmd": dev_cmds[action], "mac": mac}
        if safe_mode and not confirm:
            return _safe_mode_preview(action, body)
        return await unifi_service.request("POST", f"/api/s/{site}/cmd/devmgr", json_body=body)

    if action == "locate_device":
        mac = _normalize_mac(args.get("mac"))
        if not mac:
            return {"ok": False, "error": "'locate_device' needs a valid MAC address in mac."}
        cmd = "set-locate" if args.get("enabled", True) else "unset-locate"
        body = {"cmd": cmd, "mac": mac}
        if safe_mode and not confirm:
            return _safe_mode_preview(action, body)
        return await unifi_service.request("POST", f"/api/s/{site}/cmd/devmgr", json_body=body)

    sta_cmds = {
        "block_client": "block-sta",
        "unblock_client": "unblock-sta",
        "reconnect_client": "kick-sta",
    }
    if action in sta_cmds:
        mac = _normalize_mac(args.get("mac"))
        if not mac:
            return {"ok": False, "error": f"'{action}' needs a valid MAC address in mac."}
        body = {"cmd": sta_cmds[action], "mac": mac}
        if safe_mode and not confirm:
            return _safe_mode_preview(action, body)
        return await unifi_service.request("POST", f"/api/s/{site}/cmd/stamgr", json_body=body)

    if action == "set_wlan_enabled":
        wlan_id = str(args.get("wlan_id") or "").strip()
        if not _OBJECT_ID_RE.match(wlan_id) or args.get("enabled") is None:
            return {
                "ok": False,
                "error": "'set_wlan_enabled' needs: wlan_id (the WLAN's 24-character hex _id) and enabled.",
            }
        body = {"enabled": bool(args["enabled"])}
        if safe_mode and not confirm:
            return _safe_mode_preview(action, {"wlan_id": wlan_id, **body})
        return await unifi_service.request("PUT", f"/api/s/{site}/rest/wlanconf/{wlan_id}", json_body=body)

    if action == "api_request":
        method = str(args.get("method") or "").strip().upper()
        endpoint = str(args.get("endpoint") or "").strip()
        if method not in ("POST", "PUT", "PATCH", "DELETE"):
            return {"ok": False, "error": "'api_request' method must be POST, PUT, PATCH, or DELETE."}
        if not _is_allowed_unifi_path(endpoint):
            return {
                "ok": False,
                "error": "'api_request' endpoint must start with '/integration/v1/' or '/api/s/' "
                "and contain no '..', '//', '%', '?' or '#'.",
            }
        body = args.get("payload") if isinstance(args.get("payload"), dict) else None
        params = args.get("params") if isinstance(args.get("params"), dict) else None
        if safe_mode and not confirm:
            return _safe_mode_preview("api_request", {"method": method, "endpoint": endpoint, "payload": body, "params": params})
        return await unifi_service.request(method, endpoint, params=params, json_body=body)

    return {"ok": False, "error": f"Unknown action '{action}'."}
