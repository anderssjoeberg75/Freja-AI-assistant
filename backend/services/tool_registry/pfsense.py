"""pfSense firewall & network tools for F.R.E.J.A. (via pfSense REST API v2):
- `pfsense_query`: read system status, interfaces, firewall rules, aliases, DHCP leases,
  analyze firewall logs, and audit rules for security risks.
- `pfsense_manage`: create or delete firewall rules and apply pending firewall changes
  (safe-mode dry-run by default unless `confirm=True`).
"""

from typing import Any, Dict, Literal, Optional

from pydantic import BaseModel, Field

from ._registry import registry
from backend.services.pfsense_service import (
    analyze_traffic_logs,
    audit_firewall_rules,
    pfsense_service,
)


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
    ] = Field(
        description=(
            "What to inspect on pfSense: 'system_status' (system health and interfaces), "
            "'firewall_rules' (list rules, optionally filtered by interface), "
            "'aliases' (configured firewall aliases), 'dhcp_leases' (active/static DHCP leases), "
            "'analyze_logs' (summarize blocked IPs, targeted ports, and protocols), "
            "'audit_rules' (check rules for security risks such as any->any on WAN), "
            "'wireguard' (WireGuard tunnels and peers), "
            "'nat_outbound' (outbound NAT mode and mappings)."
        )
    )
    interface: Optional[str] = Field(default=None, description="Optional interface filter (e.g. 'wan', 'lan').")
    limit: Optional[int] = Field(default=None, description="analyze_logs: number of recent log entries (default 100).")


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
        return await pfsense_service.request("GET", "/api/v2/services/dhcpd/leases")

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

    return {
        "ok": False,
        "error": (
            f"Unknown action '{action}'. Use one of: "
            "system_status, firewall_rules, aliases, dhcp_leases, analyze_logs, audit_rules, wireguard, nat_outbound."
        ),
    }


class PfSenseManageArgs(BaseModel):
    action: Literal["create_rule", "delete_rule", "apply_changes"] = Field(
        description=(
            "Mutation to perform on pfSense: 'create_rule', 'delete_rule', or 'apply_changes'. "
            "In safe mode, calls with confirm=false return a dry-run preview."
        )
    )
    interface: Optional[str] = Field(default=None, description="create_rule: interface name (e.g. 'lan', 'wan').")
    rule_type: Optional[str] = Field(default=None, description="create_rule: 'pass', 'block', or 'reject'.")
    protocol: Optional[str] = Field(default=None, description="create_rule: 'tcp', 'udp', 'tcp/udp', 'icmp', or 'any'.")
    source: Optional[str] = Field(default=None, description="create_rule: source IP/CIDR or 'any'.")
    destination: Optional[str] = Field(default=None, description="create_rule: destination IP/CIDR or 'any'.")
    dst_port: Optional[str] = Field(default=None, description="create_rule: destination port or range (e.g. '443').")
    descr: Optional[str] = Field(default=None, description="create_rule: rule description.")
    log: Optional[bool] = Field(default=True, description="create_rule: log matching packets (default true).")
    rule_id: Optional[int] = Field(default=None, description="delete_rule: numeric rule ID.")
    apply: Optional[bool] = Field(default=False, description="create_rule / delete_rule: apply changes immediately.")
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
        "Modify pfSense firewall rules (create_rule, delete_rule, apply_changes). "
        "Protected by safe-mode dry-run unless confirm=true."
    ),
    permission_key="freja_tool_pfsense_manage_allowed",
    args_schema=PfSenseManageArgs,
)
async def exec_pfsense_manage(args: dict) -> dict:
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
            "log": bool(args.get("log", True)),
        }
        if args.get("dst_port"):
            payload["destination_port"] = str(args["dst_port"])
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

    if action == "apply_changes":
        if safe_mode and not confirm:
            return _safe_mode_preview("apply_changes", {})
        applied = await pfsense_service.request("POST", "/api/v2/firewall/apply", json_body={})
        if not applied.get("ok"):
            return applied
        return {"ok": True, "data": {"status": "applied", "result": applied["data"]}}

    return {"ok": False, "error": f"Unknown action '{action}'. Use one of: create_rule, delete_rule, apply_changes."}
