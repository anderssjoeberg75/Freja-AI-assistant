"""pfSense firewall & network tools for F.R.E.J.A. (via pfSense REST API v2):
- `pfsense_query`: read system status, interfaces, firewall rules, aliases, DHCP leases,
  analyze firewall logs, and audit rules for security risks.
- `pfsense_manage`: create or delete firewall rules and apply pending firewall changes
  (safe-mode dry-run by default unless `confirm=True`).
"""

from typing import Any, Dict, Literal, Optional

from pydantic import BaseModel, Field

from ._registry import registry
from backend.services.network_security import REDACTED, is_safe_api_path, redact_network_secrets
from backend.services.pfsense_service import (
    analyze_traffic_logs,
    audit_firewall_rules,
    pfsense_service,
)


def _is_allowed_pfsense_path(endpoint: str) -> bool:
    return is_safe_api_path(endpoint, ("/api/v2/",))


class PfSenseQueryArgs(BaseModel):
    action: Literal[
        "system_status",
        "firewall_rules",
        "aliases",
        "dhcp_leases",
        "analyze_logs",
        "audit_rules",
        "wireguard",
        "nat_outbound",
        "traffic_shaper",
        "dns_overrides",
        "api_capabilities",
        "api_get",
    ] = Field(
        description=(
            "What to inspect on pfSense: 'system_status' (system health and interfaces), "
            "'firewall_rules' (list rules, optionally filtered by interface), "
            "'aliases' (configured firewall aliases), 'dhcp_leases' (active DHCP leases and static mappings), "
            "'analyze_logs' (summarize blocked IPs, targeted ports, and protocols), "
            "'audit_rules' (check rules for security risks such as any->any on WAN), "
            "'wireguard' (WireGuard tunnels and peers), "
            "'nat_outbound' (outbound NAT mode and mappings), "
            "'traffic_shaper' (configured traffic shapers, queues and limiters), "
            "'dns_overrides' (DNS Resolver host overrides), "
            "'api_capabilities' (discover all available pfSense REST API v2 endpoints and methods), "
            "'api_get' (query any pfSense REST API v2 GET endpoint starting with '/api/v2/')."
        )
    )
    interface: Optional[str] = Field(default=None, description="Optional interface filter (e.g. 'wan', 'lan').")
    limit: Optional[int] = Field(default=None, description="analyze_logs: number of recent log entries (default 100).")
    endpoint: Optional[str] = Field(default=None, description="api_get: pfSense REST API v2 path (e.g. '/api/v2/services/dns_resolver').")
    params: Optional[Dict[str, Any]] = Field(default=None, description="api_get: optional query parameters.")


@registry.register(
    name="pfsense_query",
    description=(
        "Query and analyze the pfSense firewall: system status, interfaces, firewall rules, "
        "aliases, DHCP leases, firewall traffic log analysis, and rule security audits."
    ),
    permission_key="freja_tool_pfsense_query_allowed",
    args_schema=PfSenseQueryArgs,
)
async def exec_pfsense_query(args: dict) -> dict:
    res = await _pfsense_query_raw(args)
    if isinstance(res, dict) and res.get("ok"):
        return {**res, "data": redact_network_secrets(res.get("data"))}
    return res


async def _pfsense_query_raw(args: dict) -> dict:
    action = args.get("action")
    interface = args.get("interface")

    if action == "system_status":
        sys_res = await pfsense_service.request("GET", "/api/v2/status/system")
        if not sys_res.get("ok"):
            return sys_res
        if_res = await pfsense_service.request("GET", "/api/v2/status/interfaces")
        return {
            "ok": True,
            "data": {
                "system": sys_res["data"],
                "interfaces": if_res.get("data") if if_res.get("ok") else {"error": if_res.get("error")},
            },
        }

    if action == "firewall_rules":
        res = await pfsense_service.request("GET", "/api/v2/firewall/rules")
        if not res.get("ok"):
            return res
        rules = res["data"] if isinstance(res["data"], list) else []
        if interface:
            target = interface.lower()
            rules = [r for r in rules if target in [str(i).lower() for i in (r.get("interface") or [])]]
        return {"ok": True, "data": rules}

    if action == "aliases":
        return await pfsense_service.request("GET", "/api/v2/firewall/aliases")

    if action == "dhcp_leases":
        leases_res = await pfsense_service.request("GET", "/api/v2/status/dhcp_server/leases")
        if not leases_res.get("ok"):
            leases_res = await pfsense_service.request("GET", "/api/v2/services/dhcpd/leases")
        static_res = await pfsense_service.request("GET", "/api/v2/services/dhcp_server/static_mappings")
        if not leases_res.get("ok") and not static_res.get("ok"):
            return leases_res
        return {
            "ok": True,
            "data": {
                "leases": leases_res.get("data") if leases_res.get("ok") else {"error": leases_res.get("error")},
                "static_mappings": static_res.get("data") if static_res.get("ok") else {"error": static_res.get("error")},
            },
        }

    if action == "analyze_logs":
        limit = int(args.get("limit") or 100)
        res = await pfsense_service.request("GET", "/api/v2/status/logs/firewall", params={"limit": limit})
        if not res.get("ok"):
            return res
        entries = res["data"] if isinstance(res["data"], list) else []
        return {"ok": True, "data": analyze_traffic_logs(entries)}

    if action == "audit_rules":
        res = await pfsense_service.request("GET", "/api/v2/firewall/rules")
        if not res.get("ok"):
            return res
        rules = res["data"] if isinstance(res["data"], list) else []
        if interface:
            target = interface.lower()
            rules = [r for r in rules if target in [str(i).lower() for i in (r.get("interface") or [])]]
        return {"ok": True, "data": audit_firewall_rules(rules)}

    if action == "wireguard":
        tunnels_res = await pfsense_service.request("GET", "/api/v2/vpn/wireguard/tunnels")
        peers_res = await pfsense_service.request("GET", "/api/v2/vpn/wireguard/peers")
        if not tunnels_res.get("ok") and not peers_res.get("ok"):
            return tunnels_res
        return {
            "ok": True,
            "data": {
                "tunnels": tunnels_res.get("data") if tunnels_res.get("ok") else {"error": tunnels_res.get("error")},
                "peers": peers_res.get("data") if peers_res.get("ok") else {"error": peers_res.get("error")},
            },
        }

    if action == "nat_outbound":
        mode_res = await pfsense_service.request("GET", "/api/v2/firewall/nat/outbound")
        map_res = await pfsense_service.request("GET", "/api/v2/firewall/nat/outbound/mappings")
        if not mode_res.get("ok") and not map_res.get("ok"):
            return mode_res
        return {
            "ok": True,
            "data": {
                "mode": mode_res.get("data") if mode_res.get("ok") else {"error": mode_res.get("error")},
                "mappings": map_res.get("data") if map_res.get("ok") else {"error": map_res.get("error")},
            },
        }

    if action == "traffic_shaper":
        shapers_res = await pfsense_service.request("GET", "/api/v2/firewall/traffic_shapers")
        queues_res = await pfsense_service.request("GET", "/api/v2/firewall/traffic_shaper/queues")
        limiters_res = await pfsense_service.request("GET", "/api/v2/firewall/traffic_shaper/limiters")
        if not shapers_res.get("ok") and not queues_res.get("ok") and not limiters_res.get("ok"):
            return shapers_res
        return {
            "ok": True,
            "data": {
                "shapers": shapers_res.get("data") if shapers_res.get("ok") else {"error": shapers_res.get("error")},
                "queues": queues_res.get("data") if queues_res.get("ok") else {"error": queues_res.get("error")},
                "limiters": limiters_res.get("data") if limiters_res.get("ok") else {"error": limiters_res.get("error")},
            },
        }

    if action == "dns_overrides":
        return await pfsense_service.request("GET", "/api/v2/services/dns_resolver/host_overrides")

    if action == "api_capabilities":
        schema_res = await pfsense_service.request("GET", "/api/v2/schema/openapi")
        if not schema_res.get("ok"):
            return schema_res
        paths = (schema_res.get("data") or {}).get("paths") or {}
        endpoints = {
            p: [m.upper() for m in methods.keys() if m in ("get", "post", "put", "patch", "delete")]
            for p, methods in sorted(paths.items())
            if isinstance(methods, dict)
        }
        return {"ok": True, "data": {"count": len(endpoints), "endpoints": endpoints}}

    if action == "api_get":
        endpoint = str(args.get("endpoint") or "").strip()
        if not _is_allowed_pfsense_path(endpoint):
            return {
                "ok": False,
                "error": (
                    "'api_get' requires a path starting with '/api/v2/' without "
                    "'..', '//', '%', '?' or '#'. Pass query parameters in params."
                ),
            }
        params = args.get("params") if isinstance(args.get("params"), dict) else None
        return await pfsense_service.request("GET", endpoint, params=params)

    return {
        "ok": False,
        "error": (
            f"Unknown action '{action}'. Use one of: "
            "system_status, firewall_rules, aliases, dhcp_leases, analyze_logs, audit_rules, wireguard, nat_outbound, traffic_shaper, api_capabilities, api_get."
        ),
    }


class PfSenseManageArgs(BaseModel):
    action: Literal[
        "create_rule",
        "update_rule",
        "delete_rule",
        "create_alias",
        "update_alias",
        "delete_alias",
        "apply_changes",
        "api_request",
    ] = Field(
        description=(
            "Mutation to perform on pfSense: 'create_rule', 'update_rule', 'delete_rule', "
            "'create_alias', 'update_alias', 'delete_alias', 'apply_changes', or 'api_request' "
            "(any POST/PUT/PATCH/DELETE against '/api/v2/...'). "
            "In safe mode, calls with confirm=false return a dry-run preview."
        )
    )
    interface: Optional[str] = Field(default=None, description="create_rule/update_rule: interface name (e.g. 'lan', 'wan').")
    rule_type: Optional[str] = Field(default=None, description="create_rule/update_rule: 'pass', 'block', or 'reject'.")
    protocol: Optional[str] = Field(default=None, description="create_rule/update_rule: 'tcp', 'udp', 'tcp/udp', 'icmp', or 'any'.")
    source: Optional[str] = Field(default=None, description="create_rule/update_rule: source IP/CIDR, alias, or 'any'.")
    destination: Optional[str] = Field(default=None, description="create_rule/update_rule: destination IP/CIDR, alias, or 'any'.")
    dst_port: Optional[str] = Field(default=None, description="create_rule/update_rule: destination port or range (e.g. '443').")
    descr: Optional[str] = Field(default=None, description="Rule or alias description.")
    log: Optional[bool] = Field(default=None, description="create_rule/update_rule: log matching packets (defaults to true for create_rule).")
    defaultqueue: Optional[str] = Field(default=None, description="create_rule/update_rule: traffic shaper queue name (e.g. 'qAppleTV').")
    ackqueue: Optional[str] = Field(default=None, description="create_rule/update_rule: ACK queue name (must differ from defaultqueue).")
    placement: Optional[int] = Field(default=None, description="create_rule/update_rule: 0-based rule index/order on the interface.")
    floating: Optional[bool] = Field(default=None, description="create_rule/update_rule: true for floating rule.")
    rule_id: Optional[int] = Field(default=None, description="update_rule/delete_rule: numeric rule ID.")
    alias_id: Optional[int] = Field(default=None, description="update_alias/delete_alias: numeric alias ID.")
    name: Optional[str] = Field(default=None, description="create_alias/update_alias: alias name.")
    alias_type: Optional[str] = Field(default=None, description="create_alias/update_alias: 'host', 'network', 'port', or 'url'.")
    address: Optional[list[str]] = Field(default=None, description="create_alias/update_alias: list of IPs, CIDRs, ports, or URLs.")
    detail: Optional[list[str]] = Field(default=None, description="create_alias/update_alias: optional list of per-entry descriptions.")
    method: Optional[str] = Field(default=None, description="api_request: HTTP method ('POST', 'PUT', 'PATCH', or 'DELETE').")
    endpoint: Optional[str] = Field(default=None, description="api_request: pfSense REST API v2 path (e.g. '/api/v2/vpn/wireguard/tunnel').")
    payload: Optional[Dict[str, Any]] = Field(default=None, description="api_request or extra fields: JSON body object.")
    params: Optional[Dict[str, Any]] = Field(default=None, description="api_request: optional query parameters.")
    apply: Optional[bool] = Field(default=False, description="Apply firewall changes immediately after mutation.")
    confirm: Optional[bool] = Field(default=False, description="Set true to execute the change instead of dry-run.")


def _safe_mode_preview(action: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "ok": True,
        "data": {
            "status": "confirmation_required",
            "action": action,
            "preview": payload,
            "message": f"Safe mode is enabled. Re-run '{action}' with confirm=true to apply.",
        },
    }


@registry.register(
    name="pfsense_manage",
    description=(
        "Full pfSense management via REST API v2: create/update/delete firewall rules and aliases, "
        "apply changes, or execute any 'api_request' (POST/PUT/PATCH/DELETE on '/api/v2/...'). "
        "Ask the user before changing configuration; once the user confirms, call with confirm=true to execute."
    ),
    permission_key="freja_tool_pfsense_manage_allowed",
    args_schema=PfSenseManageArgs,
)
async def exec_pfsense_manage(args: dict) -> dict:
    res = await _pfsense_manage_raw(args)
    if isinstance(res, dict) and res.get("ok"):
        return {**res, "data": redact_network_secrets(res.get("data"))}
    return res


async def _pfsense_manage_raw(args: dict) -> dict:
    action = args.get("action")
    confirm = bool(args.get("confirm", False))
    safe_mode = pfsense_service.is_safe_mode()

    if action == "create_rule":
        required = ("interface", "rule_type", "protocol", "source", "destination")
        missing = [f for f in required if not args.get(f)]
        if missing:
            return {"ok": False, "error": f"'create_rule' needs: {', '.join(missing)}."}
        payload: Dict[str, Any] = {
            "interface": [str(args["interface"]).lower()],
            "type": str(args["rule_type"]).lower(),
            "ipprotocol": "inet",
            "protocol": str(args["protocol"]).lower(),
            "source": args["source"],
            "destination": args["destination"],
            "descr": args.get("descr") or "",
            "log": True if args.get("log") is None else bool(args["log"]),
        }
        if args.get("dst_port"):
            payload["destination_port"] = str(args["dst_port"])
        if args.get("defaultqueue"):
            payload["defaultqueue"] = str(args["defaultqueue"])
        if args.get("ackqueue"):
            payload["ackqueue"] = str(args["ackqueue"])
        if args.get("placement") is not None:
            payload["placement"] = int(args["placement"])
        if args.get("floating") is not None:
            payload["floating"] = bool(args["floating"])
        if safe_mode and not confirm:
            return _safe_mode_preview("create_rule", payload)
        created = await pfsense_service.request("POST", "/api/v2/firewall/rule", json_body=payload)
        if not created.get("ok"):
            return created
        applied = None
        if args.get("apply"):
            applied = await pfsense_service.request("POST", "/api/v2/firewall/apply", json_body={})
        return {"ok": True, "data": {"status": "created", "rule": created["data"], "applied": applied}}

    if action == "delete_rule":
        rule_id = args.get("rule_id")
        if rule_id is None:
            return {"ok": False, "error": "'delete_rule' needs: rule_id."}
        if safe_mode and not confirm:
            return _safe_mode_preview("delete_rule", {"rule_id": rule_id, "apply": bool(args.get("apply"))})
        deleted = await pfsense_service.request("DELETE", "/api/v2/firewall/rule", params={"id": int(rule_id)})
        if not deleted.get("ok"):
            return deleted
        applied = None
        if args.get("apply"):
            applied = await pfsense_service.request("POST", "/api/v2/firewall/apply", json_body={})
        return {"ok": True, "data": {"status": "deleted", "result": deleted["data"], "applied": applied}}

    if action == "update_rule":
        rule_id = args.get("rule_id")
        if rule_id is None:
            return {"ok": False, "error": "'update_rule' needs: rule_id."}
        patch: Dict[str, Any] = dict(args.get("payload") or {})
        patch["id"] = int(rule_id)
        if args.get("interface"):
            patch["interface"] = [str(args["interface"]).lower()]
        if args.get("rule_type"):
            patch["type"] = str(args["rule_type"]).lower()
        if args.get("protocol"):
            patch["protocol"] = str(args["protocol"]).lower()
        if args.get("source") is not None:
            patch["source"] = args["source"]
        if args.get("destination") is not None:
            patch["destination"] = args["destination"]
        if args.get("dst_port") is not None:
            patch["destination_port"] = str(args["dst_port"])
        if args.get("descr") is not None:
            patch["descr"] = args["descr"]
        if "log" in args and args.get("log") is not None:
            patch["log"] = bool(args["log"])
        if args.get("defaultqueue") is not None:
            patch["defaultqueue"] = str(args["defaultqueue"])
        if args.get("ackqueue") is not None:
            patch["ackqueue"] = str(args["ackqueue"])
        if args.get("placement") is not None:
            patch["placement"] = int(args["placement"])
        if args.get("floating") is not None:
            patch["floating"] = bool(args["floating"])
        if safe_mode and not confirm:
            return _safe_mode_preview("update_rule", patch)
        updated = await pfsense_service.request("PATCH", "/api/v2/firewall/rule", json_body=patch)
        if not updated.get("ok"):
            return updated
        applied = await pfsense_service.request("POST", "/api/v2/firewall/apply", json_body={}) if args.get("apply") else None
        return {"ok": True, "data": {"status": "updated", "rule": updated["data"], "applied": applied}}

    if action == "create_alias":
        if not args.get("name") or not args.get("alias_type"):
            return {"ok": False, "error": "'create_alias' needs: name and alias_type."}
        payload: Dict[str, Any] = dict(args.get("payload") or {})
        payload.update({
            "name": str(args["name"]),
            "type": str(args["alias_type"]).lower(),
            "address": list(args.get("address") or []),
            "descr": args.get("descr") or "",
        })
        if args.get("detail"):
            payload["detail"] = list(args["detail"])
        if safe_mode and not confirm:
            return _safe_mode_preview("create_alias", payload)
        created = await pfsense_service.request("POST", "/api/v2/firewall/alias", json_body=payload)
        if not created.get("ok"):
            return created
        applied = await pfsense_service.request("POST", "/api/v2/firewall/apply", json_body={}) if args.get("apply") else None
        return {"ok": True, "data": {"status": "created", "alias": created["data"], "applied": applied}}

    if action == "update_alias":
        alias_id = args.get("alias_id")
        if alias_id is None:
            return {"ok": False, "error": "'update_alias' needs: alias_id."}
        patch: Dict[str, Any] = dict(args.get("payload") or {})
        patch["id"] = int(alias_id)
        if args.get("name"):
            patch["name"] = str(args["name"])
        if args.get("alias_type"):
            patch["type"] = str(args["alias_type"]).lower()
        if args.get("address") is not None:
            patch["address"] = list(args["address"])
        if args.get("detail") is not None:
            patch["detail"] = list(args["detail"])
        if args.get("descr") is not None:
            patch["descr"] = args["descr"]
        if safe_mode and not confirm:
            return _safe_mode_preview("update_alias", patch)
        updated = await pfsense_service.request("PATCH", "/api/v2/firewall/alias", json_body=patch)
        if not updated.get("ok"):
            return updated
        applied = await pfsense_service.request("POST", "/api/v2/firewall/apply", json_body={}) if args.get("apply") else None
        return {"ok": True, "data": {"status": "updated", "alias": updated["data"], "applied": applied}}

    if action == "delete_alias":
        alias_id = args.get("alias_id")
        if alias_id is None:
            return {"ok": False, "error": "'delete_alias' needs: alias_id."}
        if safe_mode and not confirm:
            return _safe_mode_preview("delete_alias", {"alias_id": alias_id, "apply": bool(args.get("apply"))})
        deleted = await pfsense_service.request("DELETE", "/api/v2/firewall/alias", params={"id": int(alias_id)})
        if not deleted.get("ok"):
            return deleted
        applied = await pfsense_service.request("POST", "/api/v2/firewall/apply", json_body={}) if args.get("apply") else None
        return {"ok": True, "data": {"status": "deleted", "result": deleted["data"], "applied": applied}}

    if action == "api_request":
        method = str(args.get("method") or "").strip().upper()
        endpoint = str(args.get("endpoint") or "").strip()
        if method not in ("POST", "PUT", "PATCH", "DELETE"):
            return {"ok": False, "error": "'api_request' method must be POST, PUT, PATCH, or DELETE."}
        if not _is_allowed_pfsense_path(endpoint):
            return {
                "ok": False,
                "error": (
                    "'api_request' endpoint must start with '/api/v2/' "
                    "and contain no '..', '//', '%', '?' or '#'."
                ),
            }
        body = args.get("payload") if isinstance(args.get("payload"), dict) else None
        params = args.get("params") if isinstance(args.get("params"), dict) else None
        if safe_mode and not confirm:
            return _safe_mode_preview("api_request", {"method": method, "endpoint": endpoint, "payload": body, "params": params})
        res = await pfsense_service.request(method, endpoint, params=params, json_body=body)
        if not res.get("ok"):
            return res
        applied = None
        if args.get("apply"):
            apply_ep = "/api/v2/services/dns_resolver/apply" if endpoint.startswith("/api/v2/services/dns_resolver/") else "/api/v2/firewall/apply"
            applied = await pfsense_service.request("POST", apply_ep, json_body={})
        return {"ok": True, "data": {"status": "completed", "result": res["data"], "applied": applied}}

    if action == "apply_changes":
        if safe_mode and not confirm:
            return _safe_mode_preview("apply_changes", {})
        applied = await pfsense_service.request("POST", "/api/v2/firewall/apply", json_body={})
        if not applied.get("ok"):
            return applied
        return {"ok": True, "data": {"status": "applied", "result": applied["data"]}}

    return {
        "ok": False,
        "error": (
            f"Unknown action '{action}'. Use one of: "
            "create_rule, update_rule, delete_rule, create_alias, update_alias, delete_alias, apply_changes, api_request."
        ),
    }
