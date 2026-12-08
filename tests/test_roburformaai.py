"""Unit and integration tests for RoburformaAI MCP health and training integration."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch, ANY
import pytest

from backend.services.tool_registry import (
    TOOL_DECLARATIONS,
    TOOL_PERMISSION_KEYS,
    EXECUTOR_MAP,
    execute_tool,
)
from backend.services.roburformaai_service import RoburformaAIService, roburformaai_service


def test_roburformaai_tools_registered():
    """Verify that all RoburformaAI tools are properly registered with permission keys."""
    names = {d["name"] for d in TOOL_DECLARATIONS}
    assert "roburformaai_query" in names
    assert "roburformaai_log_workout" in names
    assert "roburformaai_log_body_metrics" in names

    assert "roburformaai_query" in TOOL_PERMISSION_KEYS
    assert "roburformaai_log_workout" in TOOL_PERMISSION_KEYS
    assert "roburformaai_log_body_metrics" in TOOL_PERMISSION_KEYS

    assert "roburformaai_query" in EXECUTOR_MAP
    assert "roburformaai_log_workout" in EXECUTOR_MAP
    assert "roburformaai_log_body_metrics" in EXECUTOR_MAP


def test_roburformaai_schemas_are_valid():
    """Verify parameters match Gemini function declaration format."""
    for decl in TOOL_DECLARATIONS:
        if decl["name"].startswith("roburformaai_"):
            assert "name" in decl
            assert "description" in decl
            assert "parameters" in decl
            assert decl["parameters"]["type"] == "OBJECT"
            assert "properties" in decl["parameters"]


@pytest.mark.asyncio
async def test_roburformaai_service_call_mcp_success(monkeypatch):
    """Test successful MCP tool invocation and JSON decoding."""
    monkeypatch.setenv("FREJA_ROBURFORMAAI_API_KEY", "test-key")
    service = RoburformaAIService()

    fake_response = MagicMock()
    fake_response.status_code = 200
    fake_response.json.return_value = {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {
            "content": [
                {
                    "type": "text",
                    "text": '{"status": "success", "profile": {"first_name": "Anders", "training_goals": "Maraton"}}',
                }
            ],
            "isError": False,
        },
    }

    mock_client = AsyncMock()
    mock_client.post.return_value = fake_response

    with patch("backend.services.roburformaai_service.shared_client") as mock_shared:
        mock_shared.return_value.__aenter__.return_value = mock_client
        res = await service.call_mcp("get_profile", {})

        assert res.get("ok") is True
        assert res.get("status") == "success"
        assert res.get("profile", {}).get("first_name") == "Anders"

        # Verify call arguments
        mock_client.post.assert_called_once()
        call_kwargs = mock_client.post.call_args[1]
        assert call_kwargs["json"]["method"] == "tools/call"
        assert call_kwargs["json"]["params"]["name"] == "get_profile"


@pytest.mark.asyncio
async def test_roburformaai_service_call_mcp_error_handling(monkeypatch):
    """Test error handling when MCP returns an error or HTTP non-200."""
    monkeypatch.setenv("FREJA_ROBURFORMAAI_API_KEY", "test-key")
    service = RoburformaAIService()

    fake_response = MagicMock()
    fake_response.status_code = 502
    fake_response.text = "Bad Gateway"

    mock_client = AsyncMock()
    mock_client.post.return_value = fake_response

    with patch("backend.services.roburformaai_service.shared_client") as mock_shared:
        mock_shared.return_value.__aenter__.return_value = mock_client
        res = await service.call_mcp("get_profile", {})

        assert res.get("ok") is False
        assert "502" in res.get("error", "")


@pytest.mark.asyncio
async def test_roburformaai_query_overview():
    """Test execute_tool with action='summary' calling get_overview."""
    with patch.object(
        roburformaai_service,
        "get_overview",
        new_callable=AsyncMock,
        return_value={
            "ok": True,
            "status": "success",
            "profile": {"first_name": "Anders"},
            "health_summary": [{"total_steps": 8500}],
            "training_plan": [{"name": "Long run"}],
            "recent_activities": [{"name": "MyWhoosh"}],
        },
    ):
        result = await execute_tool("roburformaai_query", {"action": "summary"})
        assert result.get("ok") is True
        assert result.get("profile", {}).get("first_name") == "Anders"
        assert len(result.get("health_summary", [])) == 1


@pytest.mark.asyncio
async def test_roburformaai_log_workout_validation():
    """Test that required fields are enforced."""
    # Missing duration_minutes and activity_name should raise validation error
    result = await execute_tool("roburformaai_log_workout", {})
    assert "error" in result
    assert "activity_name" in result["error"] or "duration_minutes" in result["error"]


@pytest.mark.asyncio
async def test_roburformaai_log_workout_execution():
    """Test executing roburformaai_log_workout with valid parameters."""
    with patch.object(
        roburformaai_service,
        "call_mcp",
        new_callable=AsyncMock,
        return_value={"ok": True, "status": "success", "workout_id": "test-123"},
    ) as mock_call:
        result = await execute_tool(
            "roburformaai_log_workout",
            {
                "activity_name": "MyWhoosh tempo",
                "duration_minutes": 45.0,
                "activity_type": "cycling",
                "distance_km": 25.5,
                "feel": "stark",
            },
        )
        assert result.get("ok") is True
        assert result.get("status") == "success"
        mock_call.assert_called_once_with(
            "log_manual_workout",
            {
                "activity_name": "MyWhoosh tempo",
                "duration_minutes": 45.0,
                "date": ANY,
                "start_time": "12:00",
                "activity_type": "cycling",
                "distance_km": 25.5,
                "feel": "stark",
            },
        )
