"""Unit and integration tests for pfSense REST API v2 integration in F.R.E.J.A."""

import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from backend.services.pfsense_service import PfSenseService, pfsense_service
from backend.services.tool_registry import EXECUTOR_MAP, TOOL_DECLARATIONS, TOOL_PERMISSION_KEYS, execute_tool


def _mock_response(status_code: int, json_body=None, text: str = ""):
    res = MagicMock()
    res.status_code = status_code
    res.text = text or ""
    if json_body is not None:
        res.json.return_value = json_body
    else:
        res.json.side_effect = ValueError("not json")
    return res


def test_pfsense_tools_registered():
    names = {t["name"] for t in TOOL_DECLARATIONS}
    assert {"pfsense_query", "pfsense_manage"} <= names
    assert TOOL_PERMISSION_KEYS["pfsense_query"] == "freja_tool_pfsense_query_allowed"
    assert TOOL_PERMISSION_KEYS["pfsense_manage"] == "freja_tool_pfsense_manage_allowed"
    assert "pfsense_query" in EXECUTOR_MAP
    assert "pfsense_manage" in EXECUTOR_MAP

    for decl in TOOL_DECLARATIONS:
        if decl["name"].startswith("pfsense_"):
            params = decl["parameters"]
            assert params["type"] == "OBJECT"
            assert "action" in params["properties"]


def test_pfsense_has_no_hardcoded_key(monkeypatch):
    monkeypatch.delenv("FREJA_PFSENSE_API_KEY", raising=False)
    monkeypatch.delenv("PFSENSE_API_KEY", raising=False)
    monkeypatch.delenv("FREJA_PFSENSE_HOST", raising=False)
    monkeypatch.delenv("PFSENSE_HOST", raising=False)
    monkeypatch.setattr("backend.services.pfsense_service.get_api_key", lambda name: None)
    host, key = PfSenseService().get_host_and_key()
    assert key == ""
    assert host == ""


@pytest.mark.asyncio
async def test_pfsense_missing_config_returns_clear_error(monkeypatch):
    monkeypatch.delenv("FREJA_PFSENSE_API_KEY", raising=False)
    monkeypatch.delenv("PFSENSE_API_KEY", raising=False)
    monkeypatch.setenv("FREJA_PFSENSE_HOST", "http://192.168.0.1")
    monkeypatch.setattr("backend.services.pfsense_service.get_api_key", lambda name: None)

    res = await PfSenseService().request("GET", "/api/v2/status/system")
    assert res["ok"] is False
    assert "freja_pfsense_api_key" in res["error"]

    monkeypatch.delenv("FREJA_PFSENSE_HOST", raising=False)
    monkeypatch.delenv("PFSENSE_HOST", raising=False)
    monkeypatch.setenv("FREJA_PFSENSE_API_KEY", "test-key")
    res2 = await PfSenseService().request("GET", "/api/v2/status/system")
    assert res2["ok"] is False
    assert "freja_pfsense_host" in res2["error"]


@pytest.mark.asyncio
async def test_pfsense_settings_win_over_environment(monkeypatch):
    monkeypatch.setenv("FREJA_PFSENSE_HOST", "http://env.local")
    monkeypatch.setenv("FREJA_PFSENSE_API_KEY", "env-key")
    values = {
        "freja_pfsense_host": "http://192.168.0.1",
        "freja_pfsense_api_key": "db-key",
    }
    monkeypatch.setattr("backend.services.pfsense_service.get_api_key", values.get)

    mock_client = AsyncMock()
    mock_client.request = AsyncMock(return_value=_mock_response(200, {"data": {"uptime": "2 days"}}))
    mock_cm = AsyncMock()
    mock_cm.__aenter__.return_value = mock_client

    with patch("backend.services.pfsense_service.httpx.AsyncClient", return_value=mock_cm):
        res = await PfSenseService().request("GET", "/api/v2/status/system")

    assert res == {"ok": True, "data": {"uptime": "2 days"}}
    call_args = mock_client.request.call_args
    assert call_args.args == ("GET", "http://192.168.0.1/api/v2/status/system")
    assert call_args.kwargs["headers"]["X-API-Key"] == "db-key"


@pytest.mark.asyncio
async def test_pfsense_query_system_status_and_rules(monkeypatch):
    monkeypatch.setenv("FREJA_PFSENSE_HOST", "http://192.168.0.1")
    monkeypatch.setenv("FREJA_PFSENSE_API_KEY", "test-key")
    monkeypatch.setattr("backend.services.pfsense_service.get_api_key", lambda name: None)

    async def fake_request(method, path, *, params=None, json_body=None):
        if path == "/api/v2/status/system":
            return {"ok": True, "data": {"cpu_usage": 5}}
        if path == "/api/v2/status/interfaces":
            return {"ok": True, "data": [{"name": "wan", "status": "up"}]}
        if path == "/api/v2/firewall/rules":
            return {
                "ok": True,
                "data": [
                    {"id": 1, "interface": ["wan"], "type": "pass"},
                    {"id": 2, "interface": ["lan"], "type": "pass"},
                ],
            }
        return {"ok": False, "error": f"unexpected {path}"}

    with patch.object(pfsense_service, "request", side_effect=fake_request):
        status_res = await execute_tool("pfsense_query", {"action": "system_status"})
        assert status_res["ok"] is True
        assert status_res["data"]["system"] == {"cpu_usage": 5}
        assert status_res["data"]["interfaces"] == [{"name": "wan", "status": "up"}]

        rules_res = await execute_tool("pfsense_query", {"action": "firewall_rules", "interface": "wan"})
        assert rules_res["ok"] is True
        assert rules_res["data"] == [{"id": 1, "interface": ["wan"], "type": "pass"}]


@pytest.mark.asyncio
async def test_pfsense_query_analyze_logs_and_audit_rules():
    sample_logs = [
        {"text": "1,1677,,,em0,match,block,in,4,0x0,,64,1,0,0,TCP,6,60,203.0.113.10,192.168.0.1,12345,22,"},
        {"text": "2,1678,,,em0,match,block,in,4,0x0,,64,1,0,0,TCP,6,60,203.0.113.10,192.168.0.1,12346,443,"},
    ]
    sample_rules = [
        {"id": 1, "interface": ["wan"], "type": "pass", "source": "any", "destination": "any", "descr": "Bad WAN rule"},
        {"id": 2, "interface": ["wan"], "type": "block", "source": "any", "destination": "any", "log": False, "descr": "Quiet block"},
        {"id": 3, "interface": ["lan"], "type": "pass", "disabled": True, "descr": "Old rule"},
    ]

    async def fake_request(method, path, *, params=None, json_body=None):
        if path == "/api/v2/status/logs/firewall":
            return {"ok": True, "data": sample_logs}
        if path == "/api/v2/firewall/rules":
            return {"ok": True, "data": sample_rules}
        return {"ok": False, "error": "unexpected"}

    with patch.object(pfsense_service, "request", side_effect=fake_request):
        log_res = await execute_tool("pfsense_query", {"action": "analyze_logs", "limit": 50})
        assert log_res["ok"] is True
        assert log_res["data"]["total_entries"] == 2
        assert log_res["data"]["blocked_count"] == 2
        assert log_res["data"]["top_blocked_source_ips"][0]["ip"] == "203.0.113.10"

        audit_res = await execute_tool("pfsense_query", {"action": "audit_rules"})
        assert audit_res["ok"] is True
        findings = audit_res["data"]["findings"]
        severities = {f["severity"] for f in findings}
        assert "high" in severities
        assert "low" in severities


@pytest.mark.asyncio
async def test_pfsense_manage_safe_mode_and_confirmed(monkeypatch):
    monkeypatch.setattr("backend.services.pfsense_service.get_api_key", lambda name: None)
    monkeypatch.delenv("FREJA_PFSENSE_SAFE_MODE", raising=False)
    monkeypatch.delenv("PFSENSE_SAFE_MODE", raising=False)

    with patch.object(pfsense_service, "request", new_callable=AsyncMock) as mock_req:
        dry = await execute_tool(
            "pfsense_manage",
            {
                "action": "create_rule",
                "interface": "lan",
                "rule_type": "pass",
                "protocol": "tcp",
                "source": "any",
                "destination": "192.168.0.10",
                "dst_port": "443",
                "confirm": False,
            },
        )
        assert dry["ok"] is True
        assert dry["data"]["status"] == "confirmation_required"
        mock_req.assert_not_called()

        mock_req.side_effect = [
            {"ok": True, "data": {"id": 99}},
            {"ok": True, "data": {"applied": True}},
        ]
        confirmed = await execute_tool(
            "pfsense_manage",
            {
                "action": "create_rule",
                "interface": "lan",
                "rule_type": "pass",
                "protocol": "tcp",
                "source": "any",
                "destination": "192.168.0.10",
                "dst_port": "443",
                "apply": True,
                "confirm": True,
            },
        )
        assert confirmed["ok"] is True
        assert confirmed["data"]["status"] == "created"
        assert mock_req.call_count == 2


@pytest.mark.asyncio
async def test_pfsense_manage_missing_fields_and_http_errors(monkeypatch):
    res = await execute_tool("pfsense_manage", {"action": "delete_rule"})
    assert res["ok"] is False
    assert "rule_id" in res["error"]

    monkeypatch.setenv("FREJA_PFSENSE_HOST", "http://192.168.0.1")
    monkeypatch.setenv("FREJA_PFSENSE_API_KEY", "bad-key")
    monkeypatch.setattr("backend.services.pfsense_service.get_api_key", lambda name: None)

    mock_client = AsyncMock()
    mock_client.request = AsyncMock(return_value=_mock_response(401, {"message": "Invalid API key"}))
    mock_cm = AsyncMock()
    mock_cm.__aenter__.return_value = mock_client

    with patch("backend.services.pfsense_service.httpx.AsyncClient", return_value=mock_cm):
        err_res = await PfSenseService().request("GET", "/api/v2/status/system")
    assert err_res["ok"] is False
    assert "401" in err_res["error"]


def test_pfsense_query_allowed_by_default_and_manage_gated():
    db_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend", "database.py"))
    with open(db_path, "r", encoding="utf-8") as f:
        source = f.read()
    assert "freja_tool_pfsense_query_allowed" in source
    assert "freja_tool_pfsense_manage_allowed" not in source


def test_client_gemini_js_matches_swedish_pfsense_inflections():
    import os
    import re
    from backend.config import PROJECT_ROOT

    js_path = os.path.join(PROJECT_ROOT, "client", "gemini.js")
    with open(js_path, "r", encoding="utf-8") as f:
        src = f.read()

    m = re.search(r"const matchPfSense = /(.+?)/i\.test\(text\);", src)
    assert m, "matchPfSense regex not found in client/gemini.js"
    pattern = re.compile(m.group(1), re.IGNORECASE)

    for phrase in (
        "analysera brandväggen",
        "kommer du åt brandväggen",
        "kolla nätverket",
        "visa reglerna",
        "öppna portarna på routern",
    ):
        assert pattern.search(phrase), f"matchPfSense did not match: {phrase!r}"


def test_client_gemini_js_pfsense_directive_asks_before_changing():
    import os
    from backend.config import PROJECT_ROOT

    js_path = os.path.join(PROJECT_ROOT, "client", "gemini.js")
    with open(js_path, "r", encoding="utf-8") as f:
        src = f.read()

    line = next((ln for ln in src.splitlines() if "[DIRECTIVE: PFSENSE FIREWALL & NETWORK]" in ln), "")
    assert line, "pfSense directive not found in client/gemini.js"
    low = line.lower()
    assert "never" in low and "ask" in low and "present" in low


def test_client_gemini_js_matches_wireguard_and_forbids_fake_scanning():
    import os
    import re
    from backend.config import PROJECT_ROOT

    js_path = os.path.join(PROJECT_ROOT, "client", "gemini.js")
    with open(js_path, "r", encoding="utf-8") as f:
        src = f.read()

    m = re.search(r"const matchPfSense = /(.+?)/i\.test\(text\);", src)
    assert m
    pattern = re.compile(m.group(1), re.IGNORECASE)
    for phrase in ("analysera setupen för wireguard", "kolla vpn och nat"):
        assert pattern.search(phrase), f"matchPfSense did not match: {phrase!r}"

    line = next((ln for ln in src.splitlines() if "[DIRECTIVE: PFSENSE FIREWALL & NETWORK]" in ln), "")
    assert "without actually calling" in line.lower() or "in the same turn" in line.lower()


@pytest.mark.asyncio
async def test_pfsense_query_wireguard_and_nat_outbound(monkeypatch):
    from backend.services.tool_registry import pfsense as pf_tools

    async def fake_request(method, path, **kwargs):
        if "tunnels" in path:
            return {"ok": True, "data": [{"name": "tun_wg0", "listenport": 51820}]}
        if "peers" in path:
            return {"ok": True, "data": [{"descr": "Anders Phone", "allowedips": "10.0.0.2/32"}]}
        if "outbound/mappings" in path:
            return {"ok": True, "data": [{"interface": "wan", "source": "192.168.1.0/24"}]}
        return {"ok": True, "data": {"mode": "automatic"}}

    monkeypatch.setattr(pf_tools.pfsense_service, "request", fake_request)

    wg_res = await pf_tools.exec_pfsense_query({"action": "wireguard"})
    assert wg_res["ok"] is True
    assert wg_res["data"]["tunnels"][0]["name"] == "tun_wg0"
    assert wg_res["data"]["peers"][0]["descr"] == "Anders Phone"

    nat_res = await pf_tools.exec_pfsense_query({"action": "nat_outbound"})
    assert nat_res["ok"] is True
    assert nat_res["data"]["mappings"][0]["interface"] == "wan"


@pytest.mark.asyncio
async def test_pfsense_query_api_get_and_validation(monkeypatch):
    from backend.services.tool_registry import pfsense as pf_tools

    async def fake_request(method, path, **kwargs):
        return {"ok": True, "data": {"method": method, "path": path, "params": kwargs.get("params")}}

    monkeypatch.setattr(pf_tools.pfsense_service, "request", fake_request)

    bad = await pf_tools.exec_pfsense_query({"action": "api_get", "endpoint": "/etc/passwd"})
    assert bad["ok"] is False

    ok = await pf_tools.exec_pfsense_query({"action": "api_get", "endpoint": "/api/v2/services/dns_resolver"})
    assert ok["ok"] is True
    assert ok["data"]["path"] == "/api/v2/services/dns_resolver"


@pytest.mark.asyncio
async def test_pfsense_manage_aliases_update_rule_and_api_request(monkeypatch):
    from backend.services.tool_registry import pfsense as pf_tools

    calls = []

    async def fake_request(method, path, **kwargs):
        calls.append((method, path, kwargs.get("json_body"), kwargs.get("params")))
        return {"ok": True, "data": {"id": 5, "method": method, "path": path}}

    monkeypatch.setattr(pf_tools.pfsense_service, "request", fake_request)
    monkeypatch.setattr(pf_tools.pfsense_service, "is_safe_mode", lambda: True)

    # Safe-mode preview for create_alias
    preview = await pf_tools.exec_pfsense_manage({
        "action": "create_alias",
        "name": "Sweden_IPs",
        "alias_type": "network",
        "address": ["192.0.2.0/24"],
        "confirm": False,
    })
    assert preview["ok"] is True
    assert preview["data"]["status"] == "confirmation_required"
    assert calls == []

    # Execute create_alias, update_alias, delete_alias, update_rule, api_request with confirm=True
    res1 = await pf_tools.exec_pfsense_manage({
        "action": "create_alias",
        "name": "Sweden_IPs",
        "alias_type": "network",
        "address": ["192.0.2.0/24"],
        "confirm": True,
    })
    assert res1["ok"] is True

    res2 = await pf_tools.exec_pfsense_manage({
        "action": "update_alias",
        "alias_id": 5,
        "address": ["192.0.2.0/24", "198.51.100.0/24"],
        "confirm": True,
    })
    assert res2["ok"] is True

    res3 = await pf_tools.exec_pfsense_manage({
        "action": "update_rule",
        "rule_id": 0,
        "source": "Sweden_IPs",
        "confirm": True,
    })
    assert res3["ok"] is True

    res4 = await pf_tools.exec_pfsense_manage({
        "action": "api_request",
        "method": "POST",
        "endpoint": "/api/v2/vpn/wireguard/tunnel",
        "payload": {"name": "tun_wg0", "enabled": True},
        "confirm": True,
    })
    assert res4["ok"] is True

    res5 = await pf_tools.exec_pfsense_manage({
        "action": "delete_alias",
        "alias_id": 5,
        "confirm": True,
    })
    assert res5["ok"] is True
    assert [c[0:2] for c in calls] == [
        ("POST", "/api/v2/firewall/alias"),
        ("PATCH", "/api/v2/firewall/alias"),
        ("PATCH", "/api/v2/firewall/rule"),
        ("POST", "/api/v2/vpn/wireguard/tunnel"),
        ("DELETE", "/api/v2/firewall/alias"),
    ]


def test_client_gemini_js_keeps_pfsense_manage_after_pfsense_query():
    import os
    from backend.config import PROJECT_ROOT

    js_path = os.path.join(PROJECT_ROOT, "client", "gemini.js")
    with open(js_path, "r", encoding="utf-8") as f:
        src = f.read()

    assert 'recentToolNames.has("pfsense_query")' in src


def test_pfsense_directive_and_tool_explain_confirm_true_after_user_ok():
    import os
    from backend.config import PROJECT_ROOT

    js_path = os.path.join(PROJECT_ROOT, "client", "gemini.js")
    with open(js_path, "r", encoding="utf-8") as f:
        js_src = f.read()
    line = next((ln for ln in js_src.splitlines() if "[DIRECTIVE: PFSENSE FIREWALL & NETWORK]" in ln), "")
    assert "confirm=true" in line

    py_path = os.path.join(PROJECT_ROOT, "backend", "services", "tool_registry", "pfsense.py")
    with open(py_path, "r", encoding="utf-8") as f:
        py_src = f.read()
    assert "once the user confirms, call with confirm=true" in py_src.lower()


@pytest.mark.asyncio
async def test_pfsense_query_dhcp_v2_traffic_shaper_and_api_capabilities(monkeypatch):
    from backend.services.tool_registry import pfsense as pf_tools

    async def fake_request(method, path, **kwargs):
        if path == "/api/v2/status/dhcp_server/leases":
            return {"ok": True, "data": [{"ip": "192.168.107.13", "hostname": "appletv"}]}
        if path == "/api/v2/services/dhcp_server/static_mappings":
            return {"ok": True, "data": [{"ipaddr": "192.168.107.13"}]}
        if path == "/api/v2/firewall/traffic_shapers":
            return {"ok": True, "data": [{"id": 0, "interface": "wan", "scheduler": "PRIQ"}]}
        if path == "/api/v2/firewall/traffic_shaper/queues":
            return {"ok": True, "data": [{"name": "qAppleTV", "priority": 7}]}
        if path == "/api/v2/firewall/traffic_shaper/limiters":
            return {"ok": True, "data": []}
        if path == "/api/v2/schema/openapi":
            return {"ok": True, "data": {"paths": {"/api/v2/firewall/traffic_shaper": {"get": {}, "post": {}}}}}
        return {"ok": False, "error": f"unexpected {path}"}

    monkeypatch.setattr(pf_tools.pfsense_service, "request", fake_request)

    dhcp = await pf_tools.exec_pfsense_query({"action": "dhcp_leases"})
    assert dhcp["ok"] is True
    assert dhcp["data"]["leases"][0]["ip"] == "192.168.107.13"
    assert dhcp["data"]["static_mappings"][0]["ipaddr"] == "192.168.107.13"

    shaper = await pf_tools.exec_pfsense_query({"action": "traffic_shaper"})
    assert shaper["ok"] is True
    assert shaper["data"]["shapers"][0]["scheduler"] == "PRIQ"
    assert shaper["data"]["queues"][0]["name"] == "qAppleTV"

    caps = await pf_tools.exec_pfsense_query({"action": "api_capabilities"})
    assert caps["ok"] is True
    assert "/api/v2/firewall/traffic_shaper" in caps["data"]["endpoints"]


@pytest.mark.asyncio
async def test_pfsense_manage_rule_supports_defaultqueue_and_placement(monkeypatch):
    from backend.services.tool_registry import pfsense as pf_tools

    captured = {}

    async def fake_request(method, path, **kwargs):
        captured["method"] = method
        captured["path"] = path
        captured["body"] = kwargs.get("json_body")
        return {"ok": True, "data": {"id": 17}}

    monkeypatch.setattr(pf_tools.pfsense_service, "request", fake_request)
    monkeypatch.setattr(pf_tools.pfsense_service, "is_safe_mode", lambda: True)

    res = await pf_tools.exec_pfsense_manage({
        "action": "update_rule",
        "rule_id": 29,
        "source": "AppleTV",
        "defaultqueue": "qAppleTV",
        "placement": 17,
        "confirm": True,
    })
    assert res["ok"] is True
    assert captured["body"]["defaultqueue"] == "qAppleTV"
    assert captured["body"]["placement"] == 17


def test_client_gemini_js_pfsense_directive_lists_api_capabilities():
    import os
    from backend.config import PROJECT_ROOT

    js_path = os.path.join(PROJECT_ROOT, "client", "gemini.js")
    with open(js_path, "r", encoding="utf-8") as f:
        src = f.read()
    line = next((ln for ln in src.splitlines() if "[DIRECTIVE: PFSENSE FIREWALL & NETWORK]" in ln), "")
    assert "traffic_shaper" in line
    assert "api_capabilities" in line


@pytest.mark.asyncio
async def test_pfsense_dns_overrides_and_dns_apply(monkeypatch):
    from backend.services.tool_registry import pfsense as pf_tools

    calls = []

    async def fake_request(method, path, **kwargs):
        calls.append((method, path))
        return {"ok": True, "data": [{"host": "unifi", "domain": "home.arpa", "ip": ["192.168.100.3"]}]}

    monkeypatch.setattr(pf_tools.pfsense_service, "request", fake_request)
    monkeypatch.setattr(pf_tools.pfsense_service, "is_safe_mode", lambda: True)

    q = await pf_tools.exec_pfsense_query({"action": "dns_overrides"})
    assert q["ok"] is True
    assert calls[-1] == ("GET", "/api/v2/services/dns_resolver/host_overrides")

    m = await pf_tools.exec_pfsense_manage({
        "action": "api_request",
        "method": "POST",
        "endpoint": "/api/v2/services/dns_resolver/host_override",
        "payload": {"host": "unifi", "domain": "home.arpa", "ip": ["192.168.100.3"]},
        "apply": True,
        "confirm": True,
    })
    assert m["ok"] is True
    assert ("POST", "/api/v2/services/dns_resolver/apply") in calls
