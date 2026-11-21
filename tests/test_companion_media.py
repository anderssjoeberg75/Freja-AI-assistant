"""Tests for companion media tools (Selfies & Video Messages)."""

import pytest
from backend.services.tool_registry import execute_tool, TOOL_DECLARATIONS, TOOL_PERMISSION_KEYS


def test_companion_tools_registered():
    names = [t["name"] for t in TOOL_DECLARATIONS]
    assert "take_selfie" in names
    assert "send_video_message" in names
    assert "take_selfie" in TOOL_PERMISSION_KEYS
    assert "send_video_message" in TOOL_PERMISSION_KEYS


@pytest.mark.asyncio
async def test_take_selfie_execution():
    result = await execute_tool("take_selfie", {
        "description": "smiling in a cozy bedroom setting",
        "caption": "Tänker på dig!",
        "persona": "gunilla"
    })
    assert result.get("ok") is True
    assert "image_url" in result
    assert result.get("caption") == "Tänker på dig!"
    assert result.get("display_type") == "image"


@pytest.mark.asyncio
async def test_send_video_message_execution():
    result = await execute_tool("send_video_message", {
        "message": "Hej min kära Anders, jag längtar efter dig!",
        "mood": "loving"
    })
    assert result.get("ok") is True
    assert result.get("display_type") == "video_message"
    assert "Hej min kära" in result.get("message", "")
