"""Tests for the Familjeliv integration: the family's calendar, shopping list, meal plan, notes
and recipes, reached through Familjeliv's MCP server with an API key."""

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from backend.services.tool_registry import (
    EXECUTOR_MAP,
    TOOL_DECLARATIONS,
    TOOL_PERMISSION_KEYS,
    execute_tool,
)
from backend.services.familjeliv_service import FamiljelivService

MCP_URL = "https://familj.example.se/mcp"


def _response(status=200, result=None, error=None, text=""):
    res = MagicMock()
    res.status_code = status
    res.text = text
    body = {"jsonrpc": "2.0", "id": 1}
    if error is not None:
        body["error"] = error
    else:
        body["result"] = result
    res.json.return_value = body
    return res


def _ok(data):
    return _response(result={"content": [{"type": "text", "text": "{}"}], "structuredContent": data,
                             "isError": False})


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv("FREJA_FAMILJELIV_MCP_URL", MCP_URL)
    monkeypatch.setenv("FREJA_FAMILJELIV_API_KEY", "fl_testkey")
    monkeypatch.setattr("backend.services.familjeliv_service.get_api_key", lambda name: None)


@pytest.fixture
def mcp(configured):
    """A mocked HTTP client; returns it so tests can set responses and inspect calls."""
    client = AsyncMock()
    client.post.return_value = _ok({"items": []})
    with patch("backend.services.familjeliv_service.shared_client") as shared:
        shared.return_value.__aenter__.return_value = client
        yield client


def _sent(client):
    return client.post.call_args.kwargs["json"]["params"]


def test_tools_are_registered_with_permission_keys():
    names = {d["name"] for d in TOOL_DECLARATIONS}
    assert {"familjeliv_query", "familjeliv_update"} <= names
    assert TOOL_PERMISSION_KEYS["familjeliv_query"] == "freja_tool_familjeliv_query_allowed"
    assert TOOL_PERMISSION_KEYS["familjeliv_update"] == "freja_tool_familjeliv_update_allowed"
    assert "familjeliv_query" in EXECUTOR_MAP and "familjeliv_update" in EXECUTOR_MAP
    for decl in TOOL_DECLARATIONS:
        if decl["name"].startswith("familjeliv_"):
            assert decl["parameters"]["type"] == "OBJECT"
            assert "action" in decl["parameters"]["required"]


@pytest.mark.asyncio
async def test_without_key_nothing_is_sent(monkeypatch):
    monkeypatch.delenv("FREJA_FAMILJELIV_API_KEY", raising=False)
    monkeypatch.setenv("FREJA_FAMILJELIV_MCP_URL", MCP_URL)
    monkeypatch.setattr("backend.services.familjeliv_service.get_api_key", lambda name: None)
    with patch("backend.services.familjeliv_service.shared_client") as shared:
        res = await FamiljelivService().call_tool("get_shopping_list", {})
        shared.assert_not_called()
    assert res["ok"] is False
    assert "freja_familjeliv_api_key" in res["error"]


@pytest.mark.asyncio
async def test_without_url_nothing_is_sent(monkeypatch):
    monkeypatch.setenv("FREJA_FAMILJELIV_API_KEY", "fl_testkey")
    monkeypatch.delenv("FREJA_FAMILJELIV_MCP_URL", raising=False)
    monkeypatch.setattr("backend.services.familjeliv_service.get_api_key", lambda name: None)
    res = await FamiljelivService().call_tool("get_shopping_list", {})
    assert res["ok"] is False
    assert "freja_familjeliv_mcp_url" in res["error"]


@pytest.mark.asyncio
async def test_settings_win_over_environment(monkeypatch, mcp):
    values = {"freja_familjeliv_mcp_url": "https://annan.example/mcp", "freja_familjeliv_api_key": "fl_fromsettings"}
    monkeypatch.setattr("backend.services.familjeliv_service.get_api_key", values.get)
    await FamiljelivService().call_tool("ping_tool", {})
    assert mcp.post.call_args.args[0] == "https://annan.example/mcp"
    assert mcp.post.call_args.kwargs["headers"]["Authorization"] == "Bearer fl_fromsettings"


@pytest.mark.asyncio
async def test_successful_call(mcp):
    mcp.post.return_value = _ok({"items": [{"id": 1, "name": "mjölk"}]})
    res = await FamiljelivService().call_tool("get_shopping_list", {})
    assert res == {"ok": True, "data": {"items": [{"id": 1, "name": "mjölk"}]}}
    assert mcp.post.call_args.args[0] == MCP_URL
    assert mcp.post.call_args.kwargs["headers"]["Authorization"] == "Bearer fl_testkey"
    body = mcp.post.call_args.kwargs["json"]
    assert body["jsonrpc"] == "2.0" and body["method"] == "tools/call"
    assert body["params"] == {"name": "get_shopping_list", "arguments": {}}


@pytest.mark.asyncio
async def test_tool_error_is_passed_on(mcp):
    mcp.post.return_value = _response(result={"content": [{"type": "text", "text": "date: Input should be a valid date"}],
                                               "isError": True})
    res = await FamiljelivService().call_tool("add_event", {"title": "X", "date": "fel"})
    assert res == {"ok": False, "error": "date: Input should be a valid date"}


@pytest.mark.asyncio
async def test_json_rpc_error(mcp):
    mcp.post.return_value = _response(error={"code": -32602, "message": "Okänt verktyg"})
    res = await FamiljelivService().call_tool("nope", {})
    assert res == {"ok": False, "error": "Okänt verktyg"}


@pytest.mark.asyncio
async def test_unauthorized_key_gives_clear_error(mcp):
    mcp.post.return_value = _response(status=401, text='{"detail":"Ogiltig API-nyckel"}')
    res = await FamiljelivService().call_tool("get_shopping_list", {})
    assert res["ok"] is False
    assert "API key" in res["error"] and "401" in res["error"]


@pytest.mark.asyncio
async def test_read_only_key_gives_clear_error(mcp):
    mcp.post.return_value = _response(status=403, text='{"detail":"API-nyckeln får bara läsa"}')
    res = await FamiljelivService().call_tool("get_shopping_list", {})
    assert res["ok"] is False
    assert "403" in res["error"]


@pytest.mark.asyncio
async def test_timeout(mcp):
    mcp.post.side_effect = httpx.TimeoutException("slow")
    res = await FamiljelivService().call_tool("get_shopping_list", {})
    assert res["ok"] is False
    assert "timed out" in res["error"]


@pytest.mark.asyncio
@pytest.mark.parametrize("args,tool,arguments", [
    ({"action": "household"}, "get_household", {}),
    ({"action": "calendar", "start": "2026-12-14", "end": "2026-12-20"}, "list_events",
     {"start": "2026-12-14", "end": "2026-12-20"}),
    ({"action": "shopping_list"}, "get_shopping_list", {}),
    ({"action": "meal_plan", "week": "2026-W51"}, "get_meal_plan", {"week": "2026-W51"}),
    ({"action": "meal_plan"}, "get_meal_plan", {}),
    ({"action": "notes", "kind": "idea"}, "list_notes", {"kind": "idea"}),
    ({"action": "notes"}, "list_notes", {"kind": "note"}),
    ({"action": "recipes", "query": "köttbullar"}, "search_recipes", {"query": "köttbullar"}),
])
async def test_query_actions_map_to_mcp_tools(mcp, args, tool, arguments):
    res = await execute_tool("familjeliv_query", args)
    assert res["ok"] is True
    assert _sent(mcp) == {"name": tool, "arguments": arguments}


@pytest.mark.asyncio
async def test_calendar_defaults_to_today(mcp):
    await execute_tool("familjeliv_query", {"action": "calendar"})
    sent = _sent(mcp)
    assert sent["name"] == "list_events"
    assert len(sent["arguments"]["start"]) == 10 and "end" not in sent["arguments"]


@pytest.mark.asyncio
@pytest.mark.parametrize("args,tool,arguments", [
    ({"action": "add_event", "title": "Tandläkare", "date": "2026-12-15", "time": "09:00", "who_id": 2},
     "add_event", {"title": "Tandläkare", "date": "2026-12-15", "time": "09:00", "who_id": 2}),
    ({"action": "add_event", "title": "Sim", "date": "2026-12-15", "repeat": "weekly", "place": "Badhuset"},
     "add_event", {"title": "Sim", "date": "2026-12-15", "repeat": "weekly", "place": "Badhuset"}),
    ({"action": "delete_event", "id": 7}, "delete_event", {"id": 7}),
    ({"action": "add_shopping_items", "items": ["2 l mjölk", "bröd"]}, "add_shopping_items",
     {"items": ["2 l mjölk", "bröd"]}),
    ({"action": "check_shopping_item", "id": 3}, "set_shopping_item_checked", {"id": 3, "checked": True}),
    ({"action": "check_shopping_item", "id": 3, "checked": False}, "set_shopping_item_checked",
     {"id": 3, "checked": False}),
    ({"action": "set_meal", "date": "2026-12-16", "title": "Tacos"}, "set_meal",
     {"date": "2026-12-16", "title": "Tacos"}),
    ({"action": "add_note", "text": "Köp present"}, "add_note", {"kind": "note", "text": "Köp present"}),
    ({"action": "add_note", "kind": "message", "text": "Gympapåsen!", "to_id": 3}, "add_note",
     {"kind": "message", "text": "Gympapåsen!", "to_id": 3}),
])
async def test_update_actions_map_to_mcp_tools(mcp, args, tool, arguments):
    res = await execute_tool("familjeliv_update", args)
    assert res["ok"] is True
    assert _sent(mcp) == {"name": tool, "arguments": arguments}


@pytest.mark.asyncio
@pytest.mark.parametrize("tool,args", [
    ("familjeliv_query", {"action": "delete_everything"}),
    ("familjeliv_update", {"action": "drop"}),
])
async def test_unknown_action_is_not_sent(mcp, tool, args):
    res = await execute_tool(tool, args)
    assert res.get("ok") is not True
    assert "action" in res["error"]
    mcp.post.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("args", [
    {"action": "add_event", "date": "2026-12-15"},
    {"action": "delete_event"},
    {"action": "add_shopping_items"},
    {"action": "check_shopping_item"},
    {"action": "set_meal", "title": "Tacos"},
    {"action": "add_note"},
])
async def test_missing_required_fields_are_not_sent(mcp, args):
    res = await execute_tool("familjeliv_update", args)
    assert res.get("ok") is not True
    assert res["error"]
    mcp.post.assert_not_called()


def test_familjeliv_tools_are_not_allowed_by_default():
    """Unlike the RoburformaAI tools, Familjeliv's tools ask before running until the user
    chooses Allow always: they read and change the whole family's data."""
    import inspect
    from backend import database
    source = inspect.getsource(database)
    assert "freja_tool_familjeliv_query_allowed" not in source
    assert "freja_tool_familjeliv_update_allowed" not in source
