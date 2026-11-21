"""Tests for the upgraded WebAgentService (incorporating ADA V2 architecture)."""

import pytest
from backend.services.web_agent_service import WebAgentService, assert_public_url, SCREEN_WIDTH, SCREEN_HEIGHT


def test_coordinate_denormalization():
    agent = WebAgentService()

    # Normalized 0-1000 coordinate values
    assert agent.denormalize_x(0) == 0
    assert agent.denormalize_x(1000) == SCREEN_WIDTH
    assert agent.denormalize_x(500) == SCREEN_WIDTH // 2

    assert agent.denormalize_y(0) == 0
    assert agent.denormalize_y(1000) == SCREEN_HEIGHT
    assert agent.denormalize_y(500) == SCREEN_HEIGHT // 2

    # None fallback
    assert agent.denormalize_x(None) == SCREEN_WIDTH // 2
    assert agent.denormalize_y(None) == SCREEN_HEIGHT // 2

    # Raw pixel values (> 1000)
    assert agent.denormalize_x(1200) == 1200
    assert agent.denormalize_y(750) == int(0.75 * SCREEN_HEIGHT)


@pytest.mark.asyncio
async def test_ssrf_guard_blocks_private_hosts():
    with pytest.raises(ValueError, match="Blocked: 'localhost'"):
        await assert_public_url("http://localhost:8888")

    with pytest.raises(ValueError, match="Blocked"):
        await assert_public_url("http://127.0.0.1:8000")

    with pytest.raises(ValueError, match="Only http"):
        await assert_public_url("file:///etc/passwd")


def test_initial_state():
    agent = WebAgentService()
    state = agent.get_state()
    assert state["ok"] is True
    assert state["status"] == "idle"
    assert state["width"] == SCREEN_WIDTH
    assert state["height"] == SCREEN_HEIGHT
