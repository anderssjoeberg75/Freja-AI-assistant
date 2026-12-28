"""Telegram Bot integration service for F.R.E.J.A."""

import asyncio
import html
import json
import logging
import os
import re
import datetime
import httpx
from backend.services.http_client import shared_client
from backend.database import append_chat_message, get_api_key
from backend.config import PROJECT_ROOT

from backend.services.reply_language import reply_language_name
from backend.services.llm_client import ToolsAlreadyExecutedError
from backend.services.tool_registry import (
    TOOL_DECLARATIONS, compact_tool_result, execute_tool, execute_tool_for_loop, split_attached_image,
)
if os.name == 'nt':
    import msvcrt
else:
    import fcntl

logger = logging.getLogger("freja.telegram")

# Active conversation history cache mapped by telegram chat_id
chat_histories = {}
# Recent message logs cache (up to 10 entries)
recent_messages = []
# Set of unauthorized chat IDs that have already received an access denied warning
_warned_unauthorized_chats = set()

def get_telegram_config():
    """Fetches Telegram bot token and authorized chat_id from environment or SQLite database."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    
    try:
        if not token:
            token = get_api_key('freja_telegram_bot_token') or token
        if not chat_id:
            chat_id = get_api_key('freja_telegram_chat_id') or chat_id
    except Exception as e:
        logger.error("[TELEGRAM] Config fetch error: %s", e)
        
    return token, chat_id

def get_gemini_api_key():
    """Retrieves the Gemini API key from the database."""
    try:
        return get_api_key('freja_gemini_apikey') or ""
    except Exception:
        return ""

TELEGRAM_MAX_MESSAGE_CHARS = 4096
EMPTY_REPLY_PLACEHOLDER = "(Freja had no text reply.)"


def split_telegram_text(text, limit=TELEGRAM_MAX_MESSAGE_CHARS):
    """Split text into chunks of at most `limit` characters, preferring line/word breaks."""
    chunks = []
    remaining = text
    while len(remaining) > limit:
        cut = remaining.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = remaining.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        chunks.append(remaining[:cut])
        remaining = remaining[cut:].lstrip("\n")
    if remaining:
        chunks.append(remaining)
    return chunks


async def send_telegram_message(token, chat_id, text, _plain_text_fallback=None, _use_html=True, _max_retries=3):
    """Send a message, splitting it to Telegram's 4096-character limit (#49.6).

    Telegram rejects empty text and text over 4096 characters with HTTP 400, which used to
    drop the reply silently. Empty text becomes a placeholder; long text is sent in several
    messages. HTML can't be split safely (a cut can land inside a tag), so a long reply is
    sent as plain text - the plain fallback when one is given.
    """
    if not text or not str(text).strip():
        logger.warning("[TELEGRAM] Reply text was empty; sending a placeholder instead.")
        return await _send_telegram_chunk(token, chat_id, EMPTY_REPLY_PLACEHOLDER, None, False, _max_retries)
    if len(text) <= TELEGRAM_MAX_MESSAGE_CHARS:
        return await _send_telegram_chunk(token, chat_id, text, _plain_text_fallback, _use_html, _max_retries)

    source = _plain_text_fallback if _plain_text_fallback else text
    chunks = split_telegram_text(source)
    logger.info("[TELEGRAM] Reply is %d characters; sending it in %d messages.", len(source), len(chunks))
    ok = True
    for chunk in chunks:
        ok = await _send_telegram_chunk(token, chat_id, chunk, None, False, _max_retries) and ok
    return ok


async def _send_telegram_chunk(token, chat_id, text, _plain_text_fallback=None, _use_html=True, _max_retries=3):
    """Sends a message to the specified Telegram Chat ID (HTML-formatted by default).

    Returns True if Telegram accepted the message. Handles HTTP 429 rate limiting by
    sleeping for `retry_after` seconds and retrying up to `_max_retries` times. On an
    HTML-parsing rejection (HTTP 400), retries once as plain text.
    """
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {"chat_id": chat_id, "text": text}
    if _use_html:
        payload["parse_mode"] = "HTML"

    for attempt in range(_max_retries):
        try:
            async with shared_client() as client:
                res = await client.post(url, json=payload, timeout=10.0)
                if res.status_code == 200:
                    return True

                if res.status_code == 429:
                    retry_after = 1.0
                    try:
                        data = res.json()
                        params = data.get("parameters", {})
                        retry_after = float(params.get("retry_after", 1.0))
                    except Exception:
                        pass
                    retry_after = min(max(retry_after, 0.5), 10.0)
                    logger.warning("[TELEGRAM] Rate-limited (429). Retrying after %ss (attempt %d/%d)...", retry_after, attempt + 1, _max_retries)
                    await asyncio.sleep(retry_after)
                    continue

                logger.error("[TELEGRAM] Send message error: HTTP %s: %s", res.status_code, res.text)
                if _use_html and _plain_text_fallback is not None and res.status_code == 400:
                    return await send_telegram_message(token, chat_id, _plain_text_fallback, _use_html=False)
                return False
        except Exception as e:
            logger.error("[TELEGRAM] Send message exception: %s", e)
            if attempt < _max_retries - 1:
                await asyncio.sleep(1.0)
                continue
            return False
    return False

async def send_telegram_photo(token, chat_id, photo_path_or_url, caption=None):
    """Sends a photo to Telegram using the bot API."""
    url = f"https://api.telegram.org/bot{token}/sendPhoto"
    local_path = photo_path_or_url
    if photo_path_or_url.startswith("/"):
        local_path = os.path.join(PROJECT_ROOT, "client", photo_path_or_url.lstrip("/"))

    try:
        async with shared_client() as client:
            if os.path.exists(local_path):
                with open(local_path, "rb") as f:
                    files = {"photo": (os.path.basename(local_path), f.read(), "image/jpeg")}
                    data = {"chat_id": chat_id}
                    if caption:
                        data["caption"] = caption
                    res = await client.post(url, data=data, files=files, timeout=30.0)
                    return res.status_code == 200
            elif photo_path_or_url.startswith("http"):
                payload = {"chat_id": chat_id, "photo": photo_path_or_url}
                if caption:
                    payload["caption"] = caption
                res = await client.post(url, json=payload, timeout=30.0)
                return res.status_code == 200
    except Exception as e:
        logger.error("[TELEGRAM] send_telegram_photo error: %s", e)
    return False

async def send_telegram_voice(token, chat_id, text, voice="sv-SE-SofieNeural", caption=None):
    """Generates an Edge TTS voice memo and transmits it as a Telegram voice note."""
    url = f"https://api.telegram.org/bot{token}/sendVoice"
    try:
        import edge_tts
        communicate = edge_tts.Communicate(text=text, voice=voice, pitch="-6Hz", rate="-3%")
        audio_bytes = bytearray()
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio_bytes.extend(chunk["data"])

        if len(audio_bytes) > 0:
            async with shared_client() as client:
                files = {"voice": ("voice.mp3", bytes(audio_bytes), "audio/mpeg")}
                data = {"chat_id": chat_id}
                if caption:
                    data["caption"] = caption
                res = await client.post(url, data=data, files=files, timeout=30.0)
                return res.status_code == 200
    except Exception as e:
        logger.error("[TELEGRAM] send_telegram_voice error: %s", e)
    return False

def markdown_to_html(text):
    """Safely escapes HTML tags and translates standard Markdown bold/italic/code tags to HTML for Telegram."""
    escaped = html.escape(text)

    # Code spans are stashed and substituted back in LAST. Applying bold/italic first meant a
    # code span containing markdown-like characters (e.g. `a*b*c`) got *,* matched by the
    # italic regex before the code regex ever ran, producing a nested <i> inside the eventual
    # <code> tag - Telegram's HTML parse_mode rejects nested tags in <code>/<pre> and the
    # sendMessage call failed with HTTP 400, silently, after the reply was already recorded
    # as sent in chat history.
    code_spans = []

    def _stash_code(m):
        code_spans.append(m.group(1))
        return f"\x00CODE{len(code_spans) - 1}\x00"

    escaped = re.sub(r'`(.*?)`', _stash_code, escaped)
    # Match double asterisks for bold -> <b>
    escaped = re.sub(r'\*\*(.*?)\*\*', r'<b>\1</b>', escaped)
    # Match single asterisks/underscores for italic -> <i>
    escaped = re.sub(r'\*(.*?)\*', r'<i>\1</i>', escaped)
    for i, content in enumerate(code_spans):
        escaped = escaped.replace(f"\x00CODE{i}\x00", f"<code>{content}</code>")
    return escaped

async def query_gemini_with_tools(contents, api_key, system_prompt):
    """Executes the conversational loop with Gemini including Python-side tools.

    Runs up to 5 turns: each turn either yields text (which we return) or a functionCall,
    which we execute and feed back as a function response. The strings returned from this
    function are delivered straight to the user's chat, so they are written in Swedish.

    Note that tool calls here are checked against the permission gate in backend/routes/tools.py,
    and the Telegram channel is also protected by the chat_id authorization check below."""
    tools = [{"functionDeclarations": TOOL_DECLARATIONS}]
    
    from backend.services import gemini_client
    url = gemini_client.build_generate_url(gemini_client.get_gemini_model())
    
    # Copy contents so we don't pollute the long-term cache memory with raw function payloads
    local_contents = list(contents)
    
    payload = {
        "contents": local_contents,
        "systemInstruction": {
            "parts": [{"text": system_prompt}]
        },
        "tools": tools,
        "generationConfig": {
            "temperature": 0.5,
            "maxOutputTokens": 2048
        }
    }
    
    executed = []  # names of tools that actually ran in this loop (#44)
    async with shared_client() as client:
        for iteration in range(5):
            try:
                res = await client.post(url, json=payload, headers=gemini_client.gemini_headers(api_key), timeout=30.0)
            except Exception as err:
                if executed:
                    raise ToolsAlreadyExecutedError(f"Gemini failed after tools ran: {err}", executed) from err
                raise
            if res.status_code != 200:
                err = Exception(f"Gemini API error (HTTP {res.status_code}): {gemini_client.scrub_secrets(res.text)}")
                if executed:
                    raise ToolsAlreadyExecutedError(str(err), executed) from err
                raise err

            try:
                res_json = res.json()
                candidates = res_json.get("candidates", [])
            except Exception as err:
                if executed:
                    raise ToolsAlreadyExecutedError(f"Gemini response error after tools ran: {err}", executed) from err
                raise
            if not candidates:
                # Swedish: delivered straight to the user's Telegram chat.
                return "Inget svar returnerades från Gemini."

            candidate = candidates[0]
            content = candidate.get("content", {})
            parts = content.get("parts", [])

            # Append response to contents history
            payload["contents"].append(content)

            func_calls = [p.get("functionCall") for p in parts if p.get("functionCall")]
            if not func_calls:
                # We got a text response
                text_parts = [p.get("text", "") for p in parts if p.get("text")]
                return "".join(text_parts)

            # Gemini may ask for several functions in one turn. Every call must be answered,
            # in order, in ONE function turn - answering only the first made the next request
            # fail with "number of function response parts must equal ..." (#43).
            from backend.routes.tools import is_tool_execution_authorized
            response_parts = []
            images = []
            for func_call in func_calls:
                try:
                    func_name = func_call.get("name")
                    func_args = func_call.get("args", {})
                    if not isinstance(func_args, dict):
                        func_args = {}
                    if not is_tool_execution_authorized(func_name, func_args):
                        logger.warning("[TELEGRAM BOT] Tool execution denied: %s (unauthorized)", func_name)
                        result = {"error": f"Tool execution unauthorized: {func_name} is disabled by the owner."}
                    else:
                        result = await execute_tool_for_loop(func_name, func_args, executed, runner=execute_tool)
                    # An image a tool returns (e.g. capture_screen) goes in as an inlineData part
                    # after the responses, so the model sees it.
                    result, image = split_attached_image(result)
                    result = compact_tool_result(result)
                    response_parts.append({"functionResponse": {"name": func_name, "response": {"result": result}}})
                    if image:
                        images.append({"inlineData": image})
                except ToolsAlreadyExecutedError:
                    raise
                except Exception as err:
                    if executed:
                        raise ToolsAlreadyExecutedError(f"Tool post-processing failed after tools ran: {err}", executed) from err
                    raise
            payload["contents"].append({"role": "user", "parts": response_parts + images})

    # Swedish: delivered straight to the user's Telegram chat (matches Freja's persona).
    return "F.R.E.J.A. avbröt konversationen: för många funktionsanrop (loop limit nådd)."


def _gemini_contents_to_ollama_messages(contents, system_prompt):
    """Converts the bot's Gemini-shaped history (role/parts) into Ollama chat messages.

    Runs once at the start of the Ollama tool loop; the loop then appends assistant and
    tool messages in Ollama's own shape. Text-only turns are all the incoming history holds
    (raw function payloads are never cached back into it), so only the text is carried over."""
    messages = [{"role": "system", "content": system_prompt}]
    for turn in contents:
        parts = turn.get("parts", [])
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
        if not text:
            continue
        role = turn.get("role", "user")
        messages.append({
            "role": "assistant" if role in ("model", "assistant") else "user",
            "content": text,
        })
    return messages


async def _telegram_tool_loop_ollama(contents, system_prompt):
    """Ollama counterpart to query_gemini_with_tools: runs the conversational tool loop
    against the local Ollama server, so the Telegram bot obeys the provider selector on
    Ollama too. Up to 5 turns - each yields either text (returned) or tool calls, which are
    executed behind the SAME permission gate as the Gemini arm and fed back. The returned
    strings go straight to the user's chat, so they are written in Swedish."""
    from backend.services import ollama_client
    from backend.routes.tools import is_tool_execution_authorized

    tools = ollama_client.gemini_tools_to_ollama(TOOL_DECLARATIONS)
    messages = _gemini_contents_to_ollama_messages(contents, system_prompt)

    executed = []  # names of tools that actually ran in this loop (#44)
    for _ in range(5):
        try:
            message = await ollama_client.chat_with_tools(messages, tools)
        except Exception as err:
            if executed:
                raise ToolsAlreadyExecutedError(f"Ollama failed after tools ran: {err}", executed) from err
            raise
        messages.append(message)

        tool_calls = message.get("tool_calls") or []
        if not tool_calls:
            # Swedish: delivered straight to the user's Telegram chat.
            return message.get("content", "") or "Inget svar returnerades från Ollama."

        pending_images = []
        for call in tool_calls:
            try:
                fn = call.get("function", {})
                func_name = fn.get("name")
                func_args = fn.get("arguments", {})
                # Ollama returns arguments as a dict on recent builds, a JSON string on older ones.
                if isinstance(func_args, str):
                    try:
                        func_args = json.loads(func_args or "{}")
                    except json.JSONDecodeError:
                        func_args = {}
                if not isinstance(func_args, dict):
                    func_args = {}

                if not is_tool_execution_authorized(func_name, func_args):
                    logger.warning("[TELEGRAM BOT] Tool execution denied: %s (unauthorized)", func_name)
                    result = {"error": f"Tool execution unauthorized: {func_name} is disabled by the owner."}
                else:
                    result = await execute_tool_for_loop(func_name, func_args, executed, runner=execute_tool)

                result, image = split_attached_image(result)
                try:
                    content = json.dumps(compact_tool_result(result), ensure_ascii=False, default=str)
                except Exception as err:
                    # Never let serialising one result escape as a plain error after tools ran:
                    # failover would re-run them (#135).
                    raise ToolsAlreadyExecutedError(f"Could not serialise the {func_name} result: {err}", executed) from err
                tool_message = {
                    "role": "tool",
                    "tool_name": func_name,
                    "content": content,
                }
                # Each result must carry the id of ITS call; without it the normaliser gave every
                # result the last call's id when one turn had several calls (#60).
                if call.get("id"):
                    tool_message["tool_call_id"] = call["id"]
                messages.append(tool_message)
                if image:
                    pending_images.append((func_name, image))
            except ToolsAlreadyExecutedError:
                raise
            except Exception as err:
                if executed:
                    raise ToolsAlreadyExecutedError(f"Ollama tool step failed after tools ran: {err}", executed) from err
                raise
        # Images go after all tool messages, so every tool message directly follows its call.
        for func_name, image in pending_images:
            messages.append({"role": "user", "content": [
                {"type": "text", "text": f"Image returned by the {func_name} tool:"},
                {"type": "image_url", "image_url": {"url": f"data:{image['mimeType']};base64,{image['data']}"}},
            ]})

    # Swedish: delivered straight to the user's Telegram chat (matches the Gemini arm).
    return "F.R.E.J.A. avbröt konversationen: för många funktionsanrop (loop limit nådd)."


telegram_lock_file = None

async def acknowledge_telegram_updates(client, get_updates_url, updates):
    """Confirms a batch of updates with Telegram so they are never re-delivered.

    Returns the next offset. Failure is logged but not fatal: the in-memory offset still
    advances, so the worst case is the old behaviour (re-delivery only after a restart).
    """
    next_offset = max(u.get("update_id", 0) for u in updates) + 1
    try:
        await client.get(get_updates_url, params={"offset": next_offset, "timeout": 0}, timeout=10.0)
    except Exception as e:
        logger.warning("[TELEGRAM] Could not acknowledge updates up to offset %s: %s", next_offset, e)
    return next_offset


async def telegram_worker_loop():
    """Asynchronous Telegram Bot update polling loop."""
    global telegram_lock_file
    
    # Try to acquire process-level file lock to prevent multi-worker conflicts
    lock_file_path = os.path.join(PROJECT_ROOT, ".telegram_bot.lock")
    try:
        telegram_lock_file = open(lock_file_path, "w")
        if os.name == 'nt':
            telegram_lock_file.seek(0)
            msvcrt.locking(telegram_lock_file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(telegram_lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (BlockingIOError, PermissionError, OSError):
        logger.info("[TELEGRAM] Another server process is already running the Telegram Bot. Skipping polling thread.")
        return
    except Exception as e:
        logger.warning("[TELEGRAM] Lock file initialization failed: %s", e)
        
    logger.info("[TELEGRAM] Background polling worker thread initialized.")
    offset = 0
    
    async with shared_client() as client:
        while True:
            try:
                token, auth_chat_id = get_telegram_config()
                if not token:
                    await asyncio.sleep(10)
                    continue
                    
                if not auth_chat_id:
                    logger.warning("[TELEGRAM] Warning: 'freja_telegram_chat_id' is missing. Locking Telegram bot for security.")
                    await asyncio.sleep(10)
                    continue
                    
                # Fetch Telegram messages
                url = f"https://api.telegram.org/bot{token}/getUpdates"
                params = {"offset": offset, "timeout": 20}
                
                response = await client.get(url, params=params, timeout=25.0)
                
                if response.status_code != 200:
                    logger.warning("[TELEGRAM] Polling failed: HTTP %s", response.status_code)
                    await asyncio.sleep(5)
                    continue
                    
                res_json = response.json()
                updates = res_json.get("result", [])

                if updates:
                    # Acknowledge the batch with Telegram BEFORE running any tools. Telegram only
                    # marks updates as delivered when a later getUpdates sends a higher offset;
                    # if a tool restarts the process (system_update) before the next poll, the
                    # in-memory offset is lost and the same message would be re-delivered and
                    # re-executed on every start. At-most-once is the safe choice for tools.
                    await acknowledge_telegram_updates(client, url, updates)

                for update in updates:
                    update_id = update.get("update_id")
                    offset = update_id + 1
                    
                    message = update.get("message")
                    if not message:
                        continue
                        
                    chat = message.get("chat", {})
                    chat_id = str(chat.get("id"))
                    sender_id = str((message.get("from") or {}).get("id", ""))
                    chat_type = chat.get("type", "private")
                    text = message.get("text", "")
                    
                    if not text:
                        continue
                        
                    logger.info("[TELEGRAM] Message received from %s: '%s'", chat_id, text)
                    
                    # Append to recent message cache
                    current_time = datetime.datetime.now().strftime("%H:%M:%S")
                    recent_messages.append({
                        "time": current_time,
                        "chat_id": chat_id,
                        "text": text[:60] + ("..." if len(text) > 60 else ""),
                        "authorized": chat_id == auth_chat_id
                    })
                    if len(recent_messages) > 10:
                        recent_messages.pop(0)
                    
                    # Enforce chat ID authorization check. In a group chat the chat id alone
                    # would let every member drive tools, so the sender must also be the
                    # owner (freja_telegram_user_id, defaulting to the configured chat id) (#59.3).
                    if chat_id == auth_chat_id and chat_type != "private":
                        allowed_sender = (get_api_key('freja_telegram_user_id') or "").strip()
                        if not allowed_sender or sender_id != allowed_sender:
                            logger.warning(
                                "[TELEGRAM] Ignoring group message from sender %s: "
                                "set 'freja_telegram_user_id' to the owner's Telegram user id to allow it.",
                                sender_id or "unknown",
                            )
                            continue
                    if chat_id != auth_chat_id:
                        logger.warning("[TELEGRAM] Unauthorized access attempt from chat_id %s (Configured: %s)", chat_id, auth_chat_id)
                        if chat_id not in _warned_unauthorized_chats:
                            _warned_unauthorized_chats.add(chat_id)
                            await send_telegram_message(
                                token,
                                chat_id,
                                "Access Denied: This F.R.E.J.A. bot instance is locked to the owner's account."
                            )
                        continue
                        
                    # Save user message to persistent DB history
                    try:
                        append_chat_message(1, "user", text, "telegram")
                    except Exception as db_err:
                        logger.error("[TELEGRAM] Error saving user message to database: %s", db_err)

                    gemini_key = get_gemini_api_key()
                    # The bot now obeys the freja_llm_provider selector via llm_client._dispatch
                    # below, so it can run on Ollama alone. Only refuse when NEITHER engine can
                    # serve - mirrors gemini_proxy.py's guard. get_provider_status is cached (~10s).
                    from backend.services import llm_client as _llm_client
                    provider_status = await _llm_client.get_provider_status()
                    ollama_ok = bool((provider_status.get("providers", {}).get("ollama") or {}).get("ok"))
                    if not gemini_key and not ollama_ok:
                        await send_telegram_message(
                            token,
                            chat_id,
                            # Swedish: this text is delivered to the user in the chat.
                            "Fel: Ingen LLM-leverantör är tillgänglig. Kontrollera Ollama-servern eller lägg in en Gemini-nyckel i Inställningar."
                        )
                        continue
                        
                    # Load conversation history
                    if chat_id not in chat_histories:
                        chat_histories[chat_id] = []
                        
                    # Trim history to 15 messages max
                    if len(chat_histories[chat_id]) > 15:
                        chat_histories[chat_id] = chat_histories[chat_id][-15:]
                        while chat_histories[chat_id] and chat_histories[chat_id][0].get("role") != "user":
                            chat_histories[chat_id].pop(0)
                            
                    # Append user prompt
                    chat_histories[chat_id].append({
                        "role": "user",
                        "parts": [{"text": text}]
                    })
                    
                    # The prompt is written in English; the reply language comes from the
                    # shared freja_reply_language setting (backend/services/reply_language.py).
                    # Telegram's HTML parse_mode only accepts a small tag subset - anything else
                    # makes sendMessage fail with HTTP 400, hence the explicit formatting rule.
                    system_prompt = (
                        "You are FREJA, an intelligent and polite AI assistant. "
                        f"You communicate with the user via Telegram. Answer concisely and personally, in {reply_language_name()}. "
                        "Format the answers with Markdown (e.g. **bold**, *italic*, `code`). Do not write raw HTML tags.\n\n"
                        "[DIRECTIVE: SYSTEM UPDATE]\n"
                        "If the user asks you to update yourself, install updates or download new code from GitHub, "
                        "call the 'system_update' tool. Tell the user that you are starting the update and restarting.\n\n"
                        "[DIRECTIVE: CODEBASE SELF-ANALYSIS]\n"
                        "If the user asks you to analyse your code, perform an audit or suggest improvements to the source "
                        "code, you must ALWAYS call the 'codex_audit_codebase' tool. Ignore any previous error messages or apologies in the chat history. When you get the result (which contains a summary and a "
                        "path to the Markdown report), you may use the 'read_project_file' tool to read the report or source "
                        "files if you need more detail in order to answer.\n\n"

                        "[DIRECTIVE: WINDOWS OS AUTOMATION & ENVIRONMENT AWARENESS]\n"
                        "If the user asks you to do things on their Windows computer (e.g. launch a program such as Notepad, "
                        "the calculator, VLC, open a web address, browse a folder or run cmd commands), use the "
                        "'run_windows_command' tool with the appropriate arguments (open_app, open_url, open_folder or run_cmd). "
                        "Note that tools run on the backend server machine, not the client web browser. If the backend server is running on "
                        "a different OS (e.g., Linux/Docker/WSL) than the client machine (which is Windows), or if the tool returns a platform "
                        "error, you must explain this distinction clearly to the user: tell them that while their browser/client runs on Windows, "
                        "the backend server runs on Linux/Docker/WSL, and program execution happens on the backend machine.\n\n"

                        "[DIRECTIVE: DESKTOP CONTROL]\n"
                        "To operate programs on the desktop (Windows or Linux: click, type, fill in forms, use menus), use "
                        "'desktop_state' to see the screen as numbered elements and 'desktop_action' for single steps. For tasks "
                        "needing many steps, call 'run_desktop_agent' with the full task instead. Use 'manage_files' for files in "
                        "the user's home folder. Only when a command is clearly the better way, use 'run_powershell' on Windows or "
                        "'run_shell' on Linux. On a Linux backend, use 'run_linux_command' instead of 'run_windows_command'."
                    )

                    # Tell the model whether the browser HUD is currently running, so it can answer
                    # "which computer are you running on?" without guessing. See the heartbeat
                    # endpoint in backend/routes/settings.py.
                    from backend.routes.settings import get_client_status
                    client_status = get_client_status()

                    if client_status["active"]:
                        client_name_info = f" named '{client_status['client_hostname']}'" if client_status.get("client_hostname") and client_status["client_hostname"] != "Unknown" else ""
                        status_directive = (
                            f"\n\n[CLIENT HUD STATUS]\n"
                            f"- The web client (HUD) is currently ACTIVE. It is running in a browser on a client machine{client_name_info} "
                            f"with OS: {client_status['client_os']}. The backend server host is '{client_status['hostname']}' "
                            f"({client_status['system']} {client_status['release']}). The web client last sent a heartbeat "
                            f"{client_status['seconds_since_last']:.1f} seconds ago. The user can ask questions here in "
                            f"Telegram knowing that the client is active on that computer."
                        )
                    else:
                        seconds_str = f"{client_status['seconds_since_last']:.1f} seconds ago" if client_status['seconds_since_last'] else "never"
                        client_name_info = f" named '{client_status['client_hostname']}'" if client_status.get("client_hostname") and client_status["client_hostname"] != "Unknown" else ""
                        # Explicitly instruct the model that the client is inactive so it does not falsely claim the client is running.
                        status_directive = (
                            f"\n\n[CLIENT HUD STATUS]\n"
                            f"- The web client (HUD) is currently INACTIVE. No connected browser session was detected recently "
                            f"(the last heartbeat was {seconds_str}). It is not actively running right now. "
                            f"If the user asks which computer the client is running on, you must answer that the client is not currently active or running. "
                            f"You may mention that the last active session was on the machine{client_name_info} with OS: {client_status['client_os']}, but clearly state that it is offline."
                        )
 
                    system_prompt += status_directive

                    # The same authoritative backend block the HUD chat gets, so Freja's account
                    # of her own setup does not depend on which surface she is answering from.
                    # The per-provider runtime line is appended inside each _dispatch arm below,
                    # so it names whichever engine actually serves this turn (reusing the cached
                    # provider_status already fetched by the guard above).
                    try:
                        from backend.services import system_context
                        system_prompt += system_context.build_backend_context_block(
                            provider_status, client_status, client_status.get("client_os", "Unknown")
                        )
                    except Exception as ctx_err:
                        logger.warning("[TELEGRAM BOT] Could not add the backend context block: %s", ctx_err)

                    # Route the bot's tool loop through the same provider selector the HUD chat
                    # uses: pinned Gemini/Ollama run only that engine, auto fails over. Each arm
                    # appends its own runtime provider line so Freja names the engine that answered.
                    base_system_prompt = system_prompt
                    from backend.services import system_context, gemini_client, ollama_client
                    convo = chat_histories[chat_id]

                    async def _gemini_arm():
                        sp = base_system_prompt + system_context.build_runtime_provider_line(
                            "gemini", gemini_client.get_gemini_model())
                        return await query_gemini_with_tools(convo, gemini_key, sp)

                    async def _ollama_arm():
                        sp = base_system_prompt + system_context.build_runtime_provider_line(
                            "ollama", ollama_client.get_ollama_model())
                        return await _telegram_tool_loop_ollama(convo, sp)

                    try:
                        reply_text = await _llm_client._dispatch("telegram chat", _ollama_arm, _gemini_arm)
                    except Exception as e:
                        logger.error("[TELEGRAM] Response generation failed: %s", e)
                        reply_text = f"Ett fel uppstod vid generering av svar: {str(e)}"
                        
                    # Cache model response
                    chat_histories[chat_id].append({
                        "role": "model",
                        "parts": [{"text": reply_text}]
                    })
                    
                    # Save assistant response to persistent DB history
                    try:
                        append_chat_message(1, "assistant", reply_text, "telegram")
                    except Exception as db_err:
                        logger.error("[TELEGRAM] Error saving assistant response to database: %s", db_err)

                    # Format response and transmit to Telegram
                    html_reply = markdown_to_html(reply_text)
                    await send_telegram_message(token, chat_id, html_reply, _plain_text_fallback=reply_text)
                    
                    # GirlfriendGPT feature: Check if reply contains photo/selfie, send via Telegram sendPhoto
                    photo_match = re.search(r'(/media/selfies/[a-zA-Z0-9_.-]+|https?://[^\s)]+\.(?:jpg|jpeg|png))', reply_text)
                    if photo_match:
                        photo_url = photo_match.group(1)
                        logger.info("[TELEGRAM] Sending companion selfie photo: %s", photo_url)
                        await send_telegram_photo(token, chat_id, photo_url)
                    
                    # GirlfriendGPT feature: If user asked for voice or voice note, send as Telegram voice memo
                    if re.search(r'\b(röst|prata|röstmemo|röstmeddelande|ljud)\b', text, re.IGNORECASE):
                        logger.info("[TELEGRAM] Transmitting Edge TTS voice note to chat...")
                        await send_telegram_voice(token, chat_id, reply_text)
                    
            except Exception as err:
                logger.error("[TELEGRAM] Exception in loop: %s", err)
                await asyncio.sleep(5)

