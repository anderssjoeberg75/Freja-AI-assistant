"""Channel-neutral Freja conversation core.

The Telegram worker (backend/services/telegram_service.py) already implements the
provider-neutral, tool-calling turn loops (query_gemini_with_tools and
_telegram_tool_loop_ollama). This module reuses those loop functions and adds a
channel-neutral entry point, generate_freja_reply(), so the Android
/api/chat/converse endpoint runs one full Freja turn server-side without holding an
LLM key or duplicating the agent loop. User-facing reply text is Swedish;
everything else is English.

The web HUD (client/gemini.js) and the Telegram bot are intentionally left
untouched - this module only adds a new server-side surface.
"""

import datetime
import logging

from backend.database import append_chat_message, recent_chat_messages
from backend.services import gemini_client, llm_client, ollama_client
from backend.services.reply_language import reply_language_directive
from backend.services.telegram_service import (
    query_gemini_with_tools,
    _telegram_tool_loop_ollama,
)

logger = logging.getLogger("freja")

# How many prior messages to carry into the model (mirrors the web/Telegram cap of 15).
HISTORY_LIMIT = 15

# Channel-neutral behavioural directives. Persona intro and any channel-specific
# formatting rules are prepended by the caller, not stored here.
FREJA_SYSTEM_DIRECTIVES = (
    "[DIRECTIVE: CODEBASE SELF-ANALYSIS]\n"
    "If the user asks you to analyse your code, perform an audit or suggest improvements to "
    "the source code, you must ALWAYS call the 'codex_audit_codebase' tool. When you get the "
    "result (a summary plus a path to a Markdown report), you may use the 'read_project_file' "
    "tool to read the report or source files if you need more detail.\n\n"
    "[DIRECTIVE: WINDOWS OS AUTOMATION & ENVIRONMENT AWARENESS]\n"
    "If the user asks you to do things on their Windows computer (launch a program, open a web "
    "address, browse a folder or run cmd commands), use the 'run_windows_command' tool with the "
    "appropriate arguments (open_app, open_url, open_folder or run_cmd). Tools run on the backend "
    "server machine, not the client. If the tool returns a platform error, explain that the "
    "backend runs on a different OS than the client.\n\n"
    "[DIRECTIVE: DESKTOP CONTROL]\n"
    "To operate programs on the desktop (Windows or Linux: click, type, fill in forms, use "
    "menus), use 'desktop_state' to see the screen as numbered elements and 'desktop_action' "
    "for single steps. For tasks needing many steps, call 'run_desktop_agent' with the full "
    "task instead. Use 'manage_files' for files in the user's home folder. Only when a command "
    "is clearly the better way, use 'run_powershell' on Windows or 'run_shell' on Linux; the "
    "user confirms every such call. On a Linux backend, use 'run_linux_command' instead of "
    "'run_windows_command'."
)

# Voice-first persona: no Markdown, phrased for text-to-speech.
VOICE_PERSONA_INTRO = (
    "You are FREJA, Anders' intelligent, polite and witty personal AI assistant for health and "
    "training. You are FREJA - never claim to be an AI developed by Google. Answer concisely and "
    "conversationally in plain spoken language suitable for text-to-speech: no Markdown, no bullet "
    "lists, no code blocks, no emoji.\n\n"
)


class ProviderUnavailable(Exception):
    """Raised when neither Gemini nor Ollama can serve the turn."""


def _load_recent_contents(limit: int = HISTORY_LIMIT, user_id: int = 1) -> list:
    """Reads user_id's most recent chat_history rows and returns them as Gemini-shaped contents
    ([{role, parts:[{text}]}]), oldest first. 'user' maps to role 'user', anything else to
    'model'. Cross-channel, so Freja remembers context from any surface - but only that user's
    own rows (#30). The admin (user 1) also owns legacy rows stored without a user_id."""
    rows = list(recent_chat_messages(user_id, limit))
    rows.reverse()
    contents = []
    for sender, content in rows:
        role = "user" if sender == "user" else "model"
        contents.append({"role": role, "parts": [{"text": content}]})
    return contents


def _persist(sender: str, content: str, channel: str, user_id: int = 1) -> None:
    """Appends one message to user_id's chat_history. Never raises into the turn - a history
    write failure must not lose the user's reply."""
    try:
        append_chat_message(user_id, sender, content, channel)
    except Exception as db_err:
        logger.warning("converse: failed to persist %s message: %s", sender, db_err)


def _build_system_prompt(persona_intro: str) -> str:
    """persona_intro + shared directives."""
    return persona_intro + FREJA_SYSTEM_DIRECTIVES


# A small local vision model (llava:7b) follows a short, focused instruction far better than
# Freja's full system prompt (persona + PT context + tool directives), which makes it ramble
# about training plans instead of describing the picture. Keep the image instruction minimal.
VISION_SYSTEM_INSTRUCTION = (
    "You are Freja. Look carefully at the attached image and answer the user's question about "
    "it. Describe what you actually see in the image, briefly and naturally. Do not mention "
    "training plans, code, or tools unless they are visible in the image."
)


async def generate_freja_reply(
    user_text: str, *, channel: str = "android", image_base64: str | None = None, user_id: int = 1
) -> str:
    """Runs one full Freja turn and returns her Swedish reply. Persists both the user's
    message and the reply to chat_history under `channel`. Raises ProviderUnavailable when no
    LLM provider is configured/reachable.

    When `image_base64` (a raw base64 JPEG, no data: prefix) is given, it is attached to the
    user turn as an inlineData part - matching the web client's format. Only the Gemini arm is
    multimodal; the Ollama arm carries text only, so on Ollama the image is silently ignored.

    History is loaded before the user's message is persisted, so the current turn is appended
    exactly once (never duplicated by the history read)."""
    gemini_key = gemini_client.get_gemini_api_key()
    if not gemini_key:
        status = await llm_client.get_provider_status()
        ollama_ok = bool((status.get("providers", {}).get("ollama") or {}).get("ok"))
        if not ollama_ok:
            raise ProviderUnavailable(
                "No LLM provider available: no Gemini key and Ollama is unreachable."
            )

    user_parts: list[dict] = [{"text": user_text}]
    if image_base64:
        user_parts.append({"inlineData": {"mimeType": "image/jpeg", "data": image_base64}})

    contents = _load_recent_contents(user_id=user_id)
    contents.append({"role": "user", "parts": user_parts})
    # Reply language comes from the shared setting (reply_language.py), read per request.
    system_prompt = _build_system_prompt(VOICE_PERSONA_INTRO + reply_language_directive() + "\n\n")

    async def _gemini_arm():
        return await query_gemini_with_tools(contents, gemini_key, system_prompt)

    async def _ollama_arm():
        return await _telegram_tool_loop_ollama(contents, system_prompt)

    if image_base64:
        # Vision needs a multimodal model. Route by the operator's provider preference so an
        # Ollama-first setup uses the LOCAL vision model (get_ollama_vision_model, e.g. llava -
        # no Gemini spend), while a Gemini-first setup uses Gemini's multimodal arm. The
        # inlineData part built above is only consumed by the Gemini arm; the Ollama vision arm
        # takes the raw image directly.
        preference = llm_client.get_provider_preference()
        if preference in ("gemini", "auto_gemini") and gemini_key:
            reply = await _gemini_arm()
        else:
            reply = await ollama_client.generate_vision_text(
                user_text, image_base64, system_instruction=VISION_SYSTEM_INSTRUCTION + " " + reply_language_directive()
            )
    else:
        reply = await llm_client._dispatch("android converse", _ollama_arm, _gemini_arm)

    _persist("user", user_text, channel, user_id)
    _persist("assistant", reply, channel, user_id)
    return reply
