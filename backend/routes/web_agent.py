"""REST API routes for F.R.E.J.A. Visual Playwright Web Agent."""

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException

from backend.routes.auth import require_admin
from pydantic import BaseModel, Field

from backend.services.web_agent_service import (
    MAX_TASK_PROMPT_CHARS, assert_public_url, web_agent_service,
)

# Admin-only: screen capture, biometric data, workspace files and a remote-controlled
# browser are all sensitive. require_admin also rejects non-admin JWT users.
router = APIRouter(prefix="/api/web-agent", tags=["Web Agent"], dependencies=[Depends(require_admin)])


class WebAgentActionRequest(BaseModel):
    action: str  # "navigate" | "click" | "type" | "scroll" | "back" | "forward" | "reload" | "task"
    url: Optional[str] = Field(default=None, max_length=2048)
    x: Optional[int] = None
    y: Optional[int] = None
    selector: Optional[str] = None
    text: Optional[str] = None
    press_enter: bool = True
    direction: str = "down"
    amount: int = 450
    prompt: Optional[str] = Field(default=None, max_length=MAX_TASK_PROMPT_CHARS)
    max_steps: int = 4


@router.get("/state")
async def get_web_agent_state():
    """Returns the latest browser viewport screenshot, URL, title, and action log."""
    return web_agent_service.get_state()


@router.post("/action")
async def run_web_agent_action(req: WebAgentActionRequest):
    """Executes an interactive browser action or an autonomous LLM-driven web task.

    A supplied URL is checked up front (http(s) to a public host only) so the request fails
    with a clear 400 instead of reaching the browser at all (#70, #94, #95, #106). Every request
    the browser makes afterwards is still checked by the route guard in web_agent_service."""
    if req.url:
        try:
            await assert_public_url(req.url)
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err))
    if req.action == "task":
        prompt = req.prompt or req.text or req.url or ""
        return await web_agent_service.run_autonomous_task(
            prompt=prompt,
            start_url=req.url,
            max_steps=max(1, min(8, req.max_steps)),
        )
    return await web_agent_service.execute_action(
        action=req.action,
        url=req.url,
        x=req.x,
        y=req.y,
        selector=req.selector,
        text=req.text,
        press_enter=req.press_enter,
        direction=req.direction,
        amount=req.amount,
    )


@router.post("/close")
async def close_web_agent():
    """Closes the active Playwright browser session."""
    return await web_agent_service.close()

