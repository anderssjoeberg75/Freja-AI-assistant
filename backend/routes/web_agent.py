"""REST API routes for F.R.E.J.A. Visual Playwright Web Agent."""

from typing import Optional
from fastapi import APIRouter, Depends

from backend.routes.auth import require_admin
from pydantic import BaseModel

from backend.services.web_agent_service import web_agent_service

# Admin-only: screen capture, biometric data, workspace files and a remote-controlled
# browser are all sensitive. require_admin also rejects non-admin JWT users.
router = APIRouter(prefix="/api/web-agent", tags=["Web Agent"], dependencies=[Depends(require_admin)])


class WebAgentActionRequest(BaseModel):
    action: str  # "navigate" | "click" | "type" | "scroll" | "back" | "forward" | "reload" | "task"
    url: Optional[str] = None
    x: Optional[int] = None
    y: Optional[int] = None
    selector: Optional[str] = None
    text: Optional[str] = None
    press_enter: bool = True
    direction: str = "down"
    amount: int = 450
    prompt: Optional[str] = None
    max_steps: int = 4


@router.get("/state")
async def get_web_agent_state():
    """Returns the latest browser viewport screenshot, URL, title, and action log."""
    return web_agent_service.get_state()


@router.post("/action")
async def run_web_agent_action(req: WebAgentActionRequest):
    """Executes an interactive browser action or an autonomous LLM-driven web task."""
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

