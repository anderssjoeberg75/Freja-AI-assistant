"""RoburformaAI MCP integration service for F.R.E.J.A.

Connects to the RoburformaAI MCP server (https://mcp.roburformaai.app/mcp) over JSON-RPC 2.0
HTTP POST to provide training plans, workouts, health metrics (HRV, sleep, steps, recovery,
body battery), body composition, and nutrition logs for Anders.
"""

import asyncio
import json
import logging
import os
from typing import Any, Dict, Optional

import httpx

from backend.database import get_api_key
from backend.services.http_client import shared_client
from backend.services.mcp_http import mcp_url_problem, untrusted_excerpt

logger = logging.getLogger("freja.roburformaai")

DEFAULT_MCP_URL = "https://mcp.roburformaai.app/mcp"
# No API key is shipped in the source (#22/#99): set 'freja_roburformaai_api_key' in
# Settings, or the FREJA_ROBURFORMAAI_API_KEY environment variable.


class RoburformaAIService:
    """Client for RoburformaAI MCP server providing health & training tools."""

    def __init__(self):
        self._default_url = DEFAULT_MCP_URL
        self._default_key = os.environ.get("FREJA_ROBURFORMAAI_API_KEY", "")

    def get_endpoint_and_key(self) -> tuple[str, str]:
        """Resolves active MCP endpoint URL and Bearer token from keys.db."""
        url = get_api_key("freja_roburformaai_mcp_url") or self._default_url
        key = get_api_key("freja_roburformaai_api_key") or self._default_key
        if not key:
            logger.warning("[ROBURFORMAAI] No API key configured. Set 'freja_roburformaai_api_key' in Settings.")
        return url.strip(), key.strip()

    async def call_mcp(
        self,
        tool_name: str,
        arguments: Optional[Dict[str, Any]] = None,
        timeout: float = 20.0,
    ) -> Dict[str, Any]:
        """Invokes a tool on the RoburformaAI MCP server via JSON-RPC 2.0 HTTP POST."""
        url, api_key = self.get_endpoint_and_key()
        if not api_key:
            return {"ok": False, "error": "No RoburformaAI API key configured."}
        problem = mcp_url_problem(url, "RoburformaAI")
        if problem:
            logger.warning("[ROBURFORMAAI] Refusing to call %r: %s", url, problem)
            return {"ok": False, "error": problem}

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "FREJA-AI-Assistant/1.0",
        }

        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": tool_name,
                "arguments": arguments or {},
            },
        }

        try:
            async with shared_client() as client:
                res = await client.post(url, json=payload, headers=headers, timeout=timeout)

            if res.status_code != 200:
                logger.warning(
                    f"[ROBURFORMAAI] MCP tool '{tool_name}' failed with HTTP {res.status_code}: {res.text[:200]}"
                )
                return {
                    "ok": False,
                    "status_code": res.status_code,
                    "error": f"RoburformaAI server returned HTTP {res.status_code}.{untrusted_excerpt(res.text)}",
                }

            data = res.json()
            if "error" in data:
                err_info = data["error"]
                msg = err_info.get("message") if isinstance(err_info, dict) else str(err_info)
                logger.error(f"[ROBURFORMAAI] JSON-RPC error calling '{tool_name}': {msg}")
                return {"ok": False, "error": msg}

            result = data.get("result", {})
            is_error = result.get("isError", False)
            content_list = result.get("content", [])

            # Extract textual content from MCP structure
            text_blocks = []
            for item in content_list:
                if isinstance(item, dict) and item.get("type") == "text":
                    text_blocks.append(item.get("text", ""))

            combined_text = "\n".join(text_blocks).strip()

            if is_error:
                return {"ok": False, "error": combined_text or "MCP tool indicated error."}

            # Attempt to parse inner JSON payload
            try:
                parsed_json = json.loads(combined_text)
                if isinstance(parsed_json, dict):
                    parsed_json["ok"] = True
                    return parsed_json
                return {"ok": True, "data": parsed_json}
            except json.JSONDecodeError:
                return {"ok": True, "text": combined_text}

        except httpx.TimeoutException:
            logger.error(f"[ROBURFORMAAI] Request timed out while calling tool '{tool_name}'")
            return {"ok": False, "error": f"RoburformaAI request timed out after {timeout}s"}
        except Exception as exc:
            logger.error(f"[ROBURFORMAAI] Unexpected error calling tool '{tool_name}': {exc}", exc_info=True)
            return {"ok": False, "error": f"Connection error: {str(exc)}"}

    async def get_overview(self) -> Dict[str, Any]:
        """Fetches profile, recent 7-day health metrics, upcoming workouts, and recent sessions in parallel."""
        tasks = [
            self.call_mcp("get_profile", {}),
            self.call_mcp("get_health_summary", {"days": 7}),
            self.call_mcp("get_training_plan", {"days": 7}),
            self.call_mcp("list_activities", {"days": 14, "limit": 5}),
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        def extract(res):
            if isinstance(res, Exception):
                return {"error": str(res)}
            return res

        return {
            "ok": True,
            "status": "success",
            "profile": extract(results[0]).get("profile") if isinstance(results[0], dict) else {},
            "health_summary": extract(results[1]).get("daily_summaries") if isinstance(results[1], dict) else [],
            "training_plan": extract(results[2]).get("planned_sessions") if isinstance(results[2], dict) else [],
            "recent_activities": extract(results[3]).get("activities") if isinstance(results[3], dict) else [],
        }


# Global singleton instance
roburformaai_service = RoburformaAIService()
