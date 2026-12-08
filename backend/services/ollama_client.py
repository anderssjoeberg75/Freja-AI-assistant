"""Shared client for the self-hosted Llama (llama.cpp / Ollama) server on 192.168.107.15.

Mirrors gemini_client.py's shape (key/model lookup, generate_text, generate_json) so
llm_client.py can try this provider first and fall back to Gemini without callers
needing to know which one actually answered. Uses the OpenAI-compatible `/v1/models` and
`/v1/chat/completions` endpoints exposed by llama.cpp (`llama-server`) as well as Ollama.
"""

import json
from typing import Optional, List, Dict, Any
from backend.services.http_client import shared_client
from backend.services.json_repair import parse_llm_json
from backend.database import get_api_key

# Points at the box running llama.cpp / Ollama (192.168.107.15:11434). Every value below is a
# default that the settings panel can override.
DEFAULT_OLLAMA_BASE_URL = "http://192.168.107.15:11434"
DEFAULT_OLLAMA_MODEL = "gemma4:12b"
# gemma4:12b on 192.168.107.15 is natively multimodal (text, image, audio, video).
DEFAULT_OLLAMA_VISION_MODEL = "gemma4:12b"

# Context window (prompt + reply) requested per call.
DEFAULT_NUM_CTX = 12288
MIN_NUM_CTX = 1024
MAX_NUM_CTX = 131072

# How long the server keeps the model resident after a request.
DEFAULT_KEEP_ALIVE = "30m"

# Ceiling on a plain text reply.
DEFAULT_TEXT_MAX_TOKENS = 800


def get_ollama_base_url() -> str:
    """Returns the configured Llama/Ollama base URL (settings key 'freja_ollama_base_url'),
    falling back to the project default."""
    return (get_api_key("freja_ollama_base_url") or DEFAULT_OLLAMA_BASE_URL).rstrip("/")


def get_ollama_model() -> str:
    """Returns the configured Llama/Ollama model name (settings key 'freja_ollama_model'),
    falling back to the project default."""
    return get_api_key("freja_ollama_model") or DEFAULT_OLLAMA_MODEL


def get_ollama_vision_model() -> str:
    """Returns the model used for image turns (settings key 'freja_ollama_vision_model'),
    falling back to the project default (gemma4:12b)."""
    return get_api_key("freja_ollama_vision_model") or DEFAULT_OLLAMA_VISION_MODEL


def get_ollama_num_ctx() -> int:
    """Returns the configured context window (settings key 'freja_ollama_num_ctx')."""
    raw = (get_api_key("freja_ollama_num_ctx") or "").strip()
    if not raw:
        return DEFAULT_NUM_CTX
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_NUM_CTX
    if value < MIN_NUM_CTX or value > MAX_NUM_CTX:
        return DEFAULT_NUM_CTX
    return value


def get_ollama_keep_alive() -> str:
    """Returns how long the server should keep the model loaded (settings key
    'freja_ollama_keep_alive'). Falls back to the project default when unset."""
    return (get_api_key("freja_ollama_keep_alive") or "").strip() or DEFAULT_KEEP_ALIVE


_GEMINI_TO_JSON_SCHEMA_TYPES = {
    "OBJECT": "object", "STRING": "string", "ARRAY": "array",
    "NUMBER": "number", "INTEGER": "integer", "BOOLEAN": "boolean",
}


def _to_json_schema(node):
    """Converts a Gemini-dialect responseSchema (uppercase `type` values) into standard
    lowercase JSON Schema."""
    if isinstance(node, dict):
        out = {}
        for k, v in node.items():
            if k == "type" and isinstance(v, str):
                out[k] = _GEMINI_TO_JSON_SCHEMA_TYPES.get(v, v.lower())
            else:
                out[k] = _to_json_schema(v)
        return out
    if isinstance(node, list):
        return [_to_json_schema(v) for v in node]
    return node


def _extract_message(resp_json: dict) -> dict:
    """Extracts the assistant message dict from either an OpenAI/llama.cpp
    `/v1/chat/completions` response (`choices[0].message`) or a legacy Ollama `/api/chat`
    response (`message`). Handles LM Studio and reasoning models where answer text may be
    in `content` or fallback to `reasoning_content`."""
    if not isinstance(resp_json, dict):
        return {}
    msg = None
    choices = resp_json.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0]
        if isinstance(first, dict) and isinstance(first.get("message"), dict):
            msg = dict(first["message"])
    if msg is None:
        raw_msg = resp_json.get("message")
        if isinstance(raw_msg, dict):
            msg = dict(raw_msg)
    if not msg:
        return {}

    # If content is empty or blank, check reasoning_content so LM Studio answers are never empty
    if not (msg.get("content") or "").strip() and msg.get("reasoning_content"):
        msg["content"] = msg["reasoning_content"].strip()
    return msg


def _normalize_messages_for_llama(messages: list) -> list:
    """Ensures tool call and tool response messages conform to llama.cpp's OpenAI-compatible
    `/v1/chat/completions` schema (`id`, `type: 'function'`, stringified `arguments`, and
    matching `tool_call_id` on `role: 'tool'` turns)."""
    normalized = []
    last_tool_call_id = "call_0"
    # Ids of the latest assistant turn's calls, handed out in order to the tool messages that
    # follow it, so with several calls each result is attributed to its own call (#60).
    pending_ids = []

    for idx, msg in enumerate(messages or []):
        if not isinstance(msg, dict):
            continue
        role = msg.get("role", "user")
        if role == "assistant" and msg.get("tool_calls"):
            new_msg = dict(msg)
            new_tcs = []
            for tc_idx, tc in enumerate(msg.get("tool_calls") or []):
                if not isinstance(tc, dict):
                    continue
                tc_copy = dict(tc)
                tc_id = tc_copy.get("id") or f"call_{idx}_{tc_idx}"
                tc_copy["id"] = tc_id
                last_tool_call_id = tc_id
                if tc_idx == 0:
                    pending_ids = []
                pending_ids.append(tc_id)
                tc_copy.setdefault("type", "function")
                fn = dict(tc_copy.get("function") or {})
                args = fn.get("arguments", {})
                if isinstance(args, dict):
                    fn["arguments"] = json.dumps(args)
                elif args is None:
                    fn["arguments"] = "{}"
                tc_copy["function"] = fn
                new_tcs.append(tc_copy)
            new_msg["tool_calls"] = new_tcs
            normalized.append(new_msg)
        elif role == "tool":
            new_msg = dict(msg)
            if new_msg.get("tool_call_id"):
                if new_msg["tool_call_id"] in pending_ids:
                    pending_ids.remove(new_msg["tool_call_id"])
            else:
                new_msg["tool_call_id"] = pending_ids.pop(0) if pending_ids else last_tool_call_id
            normalized.append(new_msg)
        else:
            normalized.append(msg)

    return normalized


async def check_health(timeout: float = 4.0) -> dict:
    """Probes the configured Llama/Ollama server via `/v1/models` and reports whether it can
    serve requests. Never raises."""
    base_url = get_ollama_base_url()
    model = get_ollama_model()
    status = {"ok": False, "detail": "", "model": model, "base_url": base_url, "models": []}

    try:
        async with shared_client() as client:
            resp = await client.get(f"{base_url}/v1/models", timeout=timeout)
            resp.raise_for_status()
            payload = resp.json()
            installed_models = payload.get("models", []) if isinstance(payload, dict) else []
            installed_data = payload.get("data", []) if isinstance(payload, dict) else []
    except Exception as e:
        status["detail"] = f"Server unreachable: {e}"
        return status

    names = set()
    for m in installed_models:
        if isinstance(m, dict):
            name = m.get("name") or m.get("model") or m.get("id") or ""
            if name:
                names.add(name)
    for d in installed_data:
        if isinstance(d, dict):
            name = d.get("id") or d.get("name") or ""
            if name:
                names.add(name)

    status["models"] = sorted(names)
    wanted = model if ":" in model else f"{model}:latest"
    if model not in status["models"] and wanted not in status["models"]:
        status["detail"] = f"Server is online but the model '{model}' is not installed on it."
        return status

    status["ok"] = True
    status["detail"] = f"Online at {base_url}, serving {model}."
    return status


async def generate_text(prompt: str, system_instruction: str = "",
                         temperature: float = 0.2, timeout: float = 60.0,
                         max_tokens: int = DEFAULT_TEXT_MAX_TOKENS) -> str:
    """Sends a single-turn prompt to the Llama server (`/v1/chat/completions`) and returns the reply text."""
    messages = []
    if system_instruction:
        messages.append({"role": "system", "content": system_instruction})
    messages.append({"role": "user", "content": prompt})

    payload = {
        "model": get_ollama_model(),
        "messages": messages,
        "stream": False,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "reasoning_effort": "none",
        "keep_alive": get_ollama_keep_alive(),
        "options": {
            "temperature": temperature,
            "num_ctx": get_ollama_num_ctx(),
            "num_predict": max_tokens,
        },
    }
    url = f"{get_ollama_base_url()}/v1/chat/completions"
    async with shared_client() as client:
        resp = await client.post(url, json=payload, timeout=timeout)
        resp.raise_for_status()
        resp_json = resp.json()

    return _extract_message(resp_json).get("content", "")


async def generate_vision_text(prompt: str, image_base64: str, system_instruction: str = "",
                               temperature: float = 0.2, timeout: float = 120.0,
                               max_tokens: int = DEFAULT_TEXT_MAX_TOKENS) -> str:
    """Single-turn multimodal call to the Llama vision model via `/v1/chat/completions`."""
    messages = []
    if system_instruction:
        messages.append({"role": "system", "content": system_instruction})
    messages.append({
        "role": "user",
        "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"}},
        ],
    })

    payload = {
        "model": get_ollama_vision_model(),
        "messages": messages,
        "stream": False,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "keep_alive": get_ollama_keep_alive(),
        "options": {
            "temperature": temperature,
            "num_predict": max_tokens,
        },
    }
    url = f"{get_ollama_base_url()}/v1/chat/completions"
    async with shared_client() as client:
        resp = await client.post(url, json=payload, timeout=timeout)
        resp.raise_for_status()
        resp_json = resp.json()

    return _extract_message(resp_json).get("content", "")


async def generate_json(prompt: str, schema: dict = None, system_instruction: str = "",
                         temperature: float = 0.3, max_tokens: int = 3000,
                         timeout: float = 60.0) -> dict:
    """Sends a prompt to the Llama server constrained to JSON output and returns the parsed object."""
    messages = []
    if system_instruction:
        messages.append({"role": "system", "content": system_instruction})
    messages.append({"role": "user", "content": prompt})

    json_schema = _to_json_schema(schema) if schema else None
    response_format = (
        {"type": "json_schema", "json_schema": {"name": "response", "schema": json_schema}}
        if json_schema else {"type": "json_object"}
    )

    payload = {
        "model": get_ollama_model(),
        "messages": messages,
        "response_format": response_format,
        "format": json_schema if json_schema else "json",
        "stream": False,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "keep_alive": get_ollama_keep_alive(),
        "options": {
            "temperature": temperature,
            "num_ctx": get_ollama_num_ctx(),
            "num_predict": max_tokens,
        },
    }
    url = f"{get_ollama_base_url()}/v1/chat/completions"
    async with shared_client() as client:
        resp = await client.post(url, json=payload, timeout=timeout)
        resp.raise_for_status()
        resp_json = resp.json()

    text = _extract_message(resp_json).get("content", "")
    if not text:
        raise Exception("Llama server returned an empty response.")
    return parse_llm_json(text)


def gemini_tools_to_ollama(declarations: list) -> list:
    """Translates Gemini `functionDeclarations` into OpenAI-style `tools` list."""
    tools = []
    for decl in declarations:
        params = decl.get("parameters")
        params = _to_json_schema(params) if params else {"type": "object", "properties": {}}
        tools.append({
            "type": "function",
            "function": {
                "name": decl.get("name"),
                "description": decl.get("description", ""),
                "parameters": params,
            },
        })
    return tools


async def chat_with_tools(messages: list, tools: list = None, *, temperature: float = 0.5,
                          timeout: float = 90.0, max_tokens: int = 2048) -> dict:
    """Runs one `/v1/chat/completions` turn (with optional tool calling) and returns the raw
    `message` object (`content` and optional `tool_calls`)."""
    payload = {
        "model": get_ollama_model(),
        "messages": _normalize_messages_for_llama(messages),
        "stream": False,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "reasoning_effort": "none",
        "keep_alive": get_ollama_keep_alive(),
        "options": {
            "temperature": temperature,
            "num_ctx": get_ollama_num_ctx(),
            "num_predict": max_tokens,
        },
    }
    if tools:
        payload["tools"] = tools

    url = f"{get_ollama_base_url()}/v1/chat/completions"
    async with shared_client() as client:
        resp = await client.post(url, json=payload, timeout=timeout)
        resp.raise_for_status()
        resp_json = resp.json()

    return _extract_message(resp_json)


async def stream_text(prompt: str = "", system_instruction: str = "",
                      temperature: float = 0.2, timeout: float = 60.0,
                      max_tokens: int = DEFAULT_TEXT_MAX_TOKENS,
                      messages: Optional[List[Dict[str, Any]]] = None):
    """Streams token deltas from the Llama/LM Studio server (`/v1/chat/completions` with `stream=True`)."""
    if messages is None:
        messages = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})
        if prompt:
            messages.append({"role": "user", "content": prompt})

    payload = {
        "model": get_ollama_model(),
        "messages": messages,
        "stream": True,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "reasoning_effort": "none",
        "keep_alive": get_ollama_keep_alive(),
        "options": {
            "temperature": temperature,
            "num_ctx": get_ollama_num_ctx(),
            "num_predict": max_tokens,
        },
    }
    url = f"{get_ollama_base_url()}/v1/chat/completions"
    async with shared_client() as client:
        async with client.stream("POST", url, json=payload, timeout=timeout) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                line = line.strip()
                if not line or not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    chunk = json.loads(data_str)
                    choices = chunk.get("choices") or []
                    if choices:
                        delta = choices[0].get("delta") or {}
                        # Capture standard content tokens as well as visible reasoning tokens if content is empty
                        text_piece = delta.get("content")
                        if text_piece:
                            yield text_piece
                except Exception:
                    continue
