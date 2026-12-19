"""Shared Google Gemini API client.

Centralizes API-key retrieval, model selection, and text generation so that
codex_service, the gemini proxy route, and other services don't each hardcode
the endpoint URL and model name.
"""

import logging
import re

import httpx
from backend.services.http_client import shared_client
from backend.services.json_repair import parse_llm_json

from backend.database import get_api_key

logger = logging.getLogger(__name__)

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"


def get_gemini_api_key() -> str:
    """Returns the configured Gemini API key, or an empty string if unset."""
    return get_api_key("freja_gemini_apikey") or ""


def get_gemini_model() -> str:
    """Returns the configured Gemini model name (settings key 'freja_gemini_model'),
    falling back to the project default."""
    return get_api_key("freja_gemini_model") or DEFAULT_GEMINI_MODEL


def build_generate_url(model: str, api_key: str = "") -> str:
    """generateContent URL for `model`. The key is NOT part of it (#26): URLs end up in httpx
    error messages, logs and exception text. Send the key with gemini_headers() instead.
    `api_key` is accepted (and ignored) for backward compatibility."""
    return f"{GEMINI_BASE_URL}/{model}:generateContent"


def gemini_headers(api_key: str) -> dict:
    """Request headers that carry the Gemini API key."""
    return {"x-goog-api-key": api_key}


_KEY_QUERY_PARAM = re.compile(r"([?&]key=)[^&\s'\"]+", re.IGNORECASE)
_GOOGLE_API_KEY = re.compile(r"AIza[0-9A-Za-z_\-]{30,}")


def scrub_secrets(text) -> str:
    """Backstop for #26: removes the configured Gemini key (and anything shaped like a Google
    API key or a ?key= query parameter) from text bound for logs, exceptions or the HUD."""
    text = str(text)
    try:
        api_key = get_gemini_api_key()
    except Exception:
        api_key = ""
    if api_key:
        text = text.replace(api_key, "***")
    text = _KEY_QUERY_PARAM.sub(r"\1***", text)
    return _GOOGLE_API_KEY.sub("***", text)


async def check_health(timeout: float = 6.0) -> dict:
    """Probes the Gemini API and reports whether it can serve requests. Never raises - the
    admin portal's indicator needs a red/green answer, not a 500 - so every failure comes
    back as ok=False with the reason in `detail`.

    httpx puts the failing URL in its error messages and our URLs carry the API key as a
    query parameter, so the key is stripped out before the reason is handed to the portal
    (which also writes it to the system log)."""
    api_key = get_gemini_api_key()
    model = get_gemini_model()
    status = {"ok": False, "detail": "", "model": model}

    if not api_key:
        status["detail"] = "No Gemini API key is configured."
        return status

    try:
        async with shared_client() as client:
            resp = await client.get(GEMINI_BASE_URL, headers=gemini_headers(api_key), timeout=timeout)
            resp.raise_for_status()
    except httpx.HTTPStatusError as e:
        # Only the status code goes to the portal; the full error stays in the server log (#79).
        logger.warning("Gemini health check got HTTP %s: %s", e.response.status_code, scrub_secrets(e))
        status["detail"] = f"API rejected the request (HTTP {e.response.status_code}) - check the API key."
        return status
    except Exception as e:
        logger.warning("Gemini health check failed: %s", scrub_secrets(e))
        status["detail"] = "API unreachable - see the server log for details."
        return status

    status["ok"] = True
    status["detail"] = f"API reachable, using {model}."
    return status


DEFAULT_TEXT_MAX_TOKENS = 2048


async def generate_text(prompt: str, system_instruction: str = "",
                         temperature: float = 0.2, timeout: float = 60.0,
                         max_tokens: int = DEFAULT_TEXT_MAX_TOKENS) -> str:
    """Sends a single-turn text prompt to Gemini and returns the generated text.

    `max_tokens` caps `generationConfig.maxOutputTokens` - previously unset, so response
    length (and cost) was bounded only by the model's own ceiling."""
    api_key = get_gemini_api_key()
    if not api_key:
        raise Exception("Gemini API key is missing from the database.")

    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
    }
    if system_instruction:
        payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}

    url = build_generate_url(get_gemini_model(), api_key)
    async with shared_client() as client:
        resp = await client.post(url, json=payload, headers=gemini_headers(api_key), timeout=timeout)
        resp.raise_for_status()
        resp_json = resp.json()

    # Gemini can return HTTP 200 with an explicitly empty "candidates" list (e.g. a
    # safety-blocked prompt) - candidates[0] would then raise IndexError instead of a clear
    # "no output" result, since dict.get(key, default) only substitutes on a missing key.
    candidates = resp_json.get("candidates") or [{}]
    parts = candidates[0].get("content", {}).get("parts") or [{}]
    return parts[0].get("text", "")


async def generate_json(prompt: str, schema: dict = None, system_instruction: str = "",
                         temperature: float = 0.3, max_tokens: int = 3000, timeout: float = 60.0) -> dict:
    """Sends a prompt to Gemini constrained to JSON output and returns the parsed object.
    `schema` uses Gemini's responseSchema dialect (uppercase types); pass None for freeform
    JSON (the model is only told to answer with valid JSON, not a fixed shape)."""
    api_key = get_gemini_api_key()
    if not api_key:
        raise Exception("Gemini API key is missing from the database.")

    generation_config = {
        "temperature": temperature,
        "maxOutputTokens": max_tokens,
        "responseMimeType": "application/json",
    }
    if schema:
        generation_config["responseSchema"] = schema

    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": generation_config,
    }
    if system_instruction:
        payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}

    url = build_generate_url(get_gemini_model(), api_key)
    async with shared_client() as client:
        resp = await client.post(url, json=payload, headers=gemini_headers(api_key), timeout=timeout)
        resp.raise_for_status()
        resp_json = resp.json()

    candidates = resp_json.get("candidates") or [{}]
    parts = candidates[0].get("content", {}).get("parts") or [{}]
    text = parts[0].get("text", "")
    if not text:
        raise Exception("Gemini returned an empty response.")
    return parse_llm_json(text)
