"""Unified Tool Registry for F.R.E.J.A.

Defines all tool declarations in Gemini format and implements their execution in Python.
Used by both the web frontend (via API) and the Telegram bot.

Layout of this package (split out of a single 1800+ line tool_registry.py):
  _registry.py      - ToolRegistry / clean_schema - the decorator-based registry
                       infrastructure, shared by every domain submodule below.
  weather_search.py, health_data.py, calendar.py, trainer_tools.py, learning.py,
  system.py, codex_aliases.py, roburformaai.py, familjeliv.py, desktop.py
                    - one `exec_*` coroutine per tool, each registered once via
                      `@registry.register(...)` (or `registry.add(...)` for codex_aliases,
                      which wraps executors defined in backend.services.codex_service).
  This file         - imports every submodule above (so their registration side effects run),
                      then derives TOOL_DECLARATIONS, TOOL_PERMISSION_KEYS, EXECUTOR_MAP and
                      execute_tool from the single shared registry, and re-exports the names
                      other modules and tests import directly from `backend.services.tool_registry`.

Note that `execute_tool` itself does NOT enforce permissions. The permission gate is
`backend/routes/tools.py`'s `is_tool_execution_authorized`, called before dispatch on both the
HTTP path (`backend/routes/tools.py`) and the Telegram bot (`backend/services/telegram_service.py`)
- `execute_tool` is ungated by design and every caller is expected to check first.

Language convention: every string in this file is English, including tool descriptions and
tool results. The language Freja answers the user in is the shared freja_reply_language
setting (backend/services/reply_language.py), applied by the system prompts, which have the
model translate tool output into that language before replying.
"""

from ._registry import registry, ToolRegistry, clean_schema, _params_from_pydantic, ToolSpec

from . import (
    weather_search, calendar, learning, system,
    codex_aliases, workspace_web_tools,
    companion_media, roburformaai, familjeliv, desktop,
)

# ---------------------------------------------------------------------------
# DERIVED PUBLIC STRUCTURES + DISPATCH ENTRY POINT
#
# Everything below is generated from the single registry above, so the historical public
# names keep working for their existing consumers. EXECUTOR_MAP is retained for backward
# compatibility even though execute_tool no longer reads it directly.
# ---------------------------------------------------------------------------
TOOL_DECLARATIONS = registry.declarations
TOOL_PERMISSION_KEYS = registry.permission_keys
EXECUTOR_MAP = registry.executor_map


# A tool result may carry an image for the model under this key, as {"mimeType", "data"}.
# Tool loops move it out of the JSON function response and attach it as an image part, so
# the model actually sees the pixels (#34) instead of a base64 string or nothing at all.
ATTACHED_IMAGE_KEY = "attach_image"


def split_attached_image(result):
    """Returns (result without the image, image dict or None)."""
    if isinstance(result, dict) and isinstance(result.get(ATTACHED_IMAGE_KEY), dict):
        image = result[ATTACHED_IMAGE_KEY]
        if image.get("data"):
            clean = {k: v for k, v in result.items() if k != ATTACHED_IMAGE_KEY}
            clean["image"] = "attached to this message"
            return clean, {"mimeType": image.get("mimeType", "image/jpeg"), "data": image["data"]}
    return result, None


async def execute_tool(name: str, args: dict, progress_callback=None) -> dict:
    """Dispatches a tool call through the registry (arg hygiene + optional schema validation).

    Long-running tools (e.g. learn_topic) accept a `progress_callback` used by
    /api/tools/status polling; the registry introspects the executor signature so short tools
    keep a plain `(args)` signature."""
    return await registry.execute(name, args, progress_callback=progress_callback)
