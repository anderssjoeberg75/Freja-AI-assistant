"""Familjeliv MCP integration service for F.R.E.J.A.

Familjeliv is a family organiser (shared calendar, shopping list, weekly meal plan, notes and
recipes). It exposes an MCP server (JSON-RPC 2.0 over HTTP POST, stateless) at
`https://<familjeliv-server>/mcp`. Freja calls `tools/call` with an API key created in
Familjeliv under Household -> Connections (API).

No URL or key is shipped in the source: set 'freja_familjeliv_mcp_url' and
'freja_familjeliv_api_key' in Settings, or the FREJA_FAMILJELIV_MCP_URL and
FREJA_FAMILJELIV_API_KEY environment variables.
"""

import logging
import os
from typing import Any, Dict, Optional

import httpx

from backend.database import get_api_key
from backend.services.http_client import shared_client
from backend.services.mcp_http import mcp_url_problem, untrusted_excerpt

logger = logging.getLogger("freja.familjeliv")

URL_SETTING = "freja_familjeliv_mcp_url"
KEY_SETTING = "freja_familjeliv_api_key"


class FamiljelivService:
    """Client for Familjeliv's MCP server."""

    def get_endpoint_and_key(self) -> tuple[str, str]:
        """Settings in keys.db win over the environment variables."""
        url = get_api_key(URL_SETTING) or os.environ.get("FREJA_FAMILJELIV_MCP_URL", "")
        key = get_api_key(KEY_SETTING) or os.environ.get("FREJA_FAMILJELIV_API_KEY", "")
        return url.strip(), key.strip()

    async def call_tool(
        self, name: str, arguments: Optional[Dict[str, Any]] = None, timeout: float = 20.0
    ) -> Dict[str, Any]:
        """Runs one Familjeliv MCP tool. Returns {"ok": True, "data": ...} or {"ok": False, "error": ...}."""
        url, api_key = self.get_endpoint_and_key()
        if not url:
            return {"ok": False, "error": f"Familjeliv is not configured: set '{URL_SETTING}' in Settings."}
        if not api_key:
            return {"ok": False, "error": f"No Familjeliv API key configured: set '{KEY_SETTING}' in Settings."}
        problem = mcp_url_problem(url, "Familjeliv")
        if problem:
            logger.warning("[FAMILJELIV] Refusing to call %r: %s", url, problem)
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
            "params": {"name": name, "arguments": arguments or {}},
        }

        try:
            async with shared_client() as client:
                res = await client.post(url, json=payload, headers=headers, timeout=timeout)
        except httpx.TimeoutException:
            logger.error(f"[FAMILJELIV] Request timed out while calling tool '{name}'")
            return {"ok": False, "error": f"Familjeliv request timed out after {timeout}s"}
        except Exception as exc:
            logger.error(f"[FAMILJELIV] Connection error calling tool '{name}': {exc}")
            return {"ok": False, "error": f"Could not reach Familjeliv: {exc}"}

        if res.status_code in (401, 403):
            logger.warning(f"[FAMILJELIV] Tool '{name}' refused with HTTP {res.status_code}")
            return {
                "ok": False,
                "error": (
                    f"Familjeliv refused the API key (HTTP {res.status_code}).{untrusted_excerpt(res.text)} "
                    "Check that the key exists in Familjeliv and may write if this was a change."
                ),
            }
        if res.status_code != 200:
            logger.warning(f"[FAMILJELIV] Tool '{name}' failed with HTTP {res.status_code}: {res.text[:200]}")
            return {"ok": False, "error": f"Familjeliv returned HTTP {res.status_code}.{untrusted_excerpt(res.text)}"}

        try:
            data = res.json()
        except ValueError:
            return {"ok": False, "error": "Familjeliv returned a response that is not JSON."}
        if data.get("error"):
            err = data["error"]
            return {"ok": False, "error": err.get("message") if isinstance(err, dict) else str(err)}

        result = data.get("result") or {}
        text = "\n".join(
            c.get("text", "") for c in result.get("content", []) if isinstance(c, dict) and c.get("type") == "text"
        ).strip()
        if result.get("isError"):
            logger.info(f"[FAMILJELIV] Tool '{name}' reported an error: {text[:200]}")
            return {"ok": False, "error": text or "Familjeliv reported an error."}
        return {"ok": True, "data": result.get("structuredContent", text)}


familjeliv_service = FamiljelivService()
