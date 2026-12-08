"""Provider-neutral LLM facade for Freja's backend.

Which engine answers is an operator setting (`freja_llm_provider`, chosen in the admin
portal): "auto" tries the self-hosted Ollama server first and falls back to the Google
Gemini API when Ollama is unreachable/fails, while "ollama" and "gemini" pin every call
to that one provider. Every backend call site that used to talk to Gemini directly goes
through here instead, so provider selection lives in one place rather than being repeated
at every caller.

Which provider actually served a call is recorded on a context variable so endpoints can
surface it to the UI (see get_active_provider). It is stored per async context, so
concurrent requests never clobber each other's value. For a request-independent view of
what is reachable right now - what the admin portal's indicator draws - see
check_providers().
"""

import asyncio
import contextvars
import logging
import time

from backend.database import get_api_key
from backend.services import ollama_client, gemini_client

logger = logging.getLogger("freja")

PROVIDER_AUTO = "auto"
PROVIDER_AUTO_GEMINI = "auto_gemini"
PROVIDER_OLLAMA = "ollama"
PROVIDER_GEMINI = "gemini"
VALID_PREFERENCES = (PROVIDER_AUTO, PROVIDER_AUTO_GEMINI, PROVIDER_OLLAMA, PROVIDER_GEMINI)

# Records which provider served the most recent call in the current async context.
# A ContextVar (not a module global) so concurrent requests stay isolated.
_active_provider: contextvars.ContextVar = contextvars.ContextVar(
    "freja_llm_active_provider", default="unknown"
)


def get_active_provider() -> str:
    """Returns which provider served the most recent llm_client call in this async
    context: "ollama", "gemini", or "unknown" if none has run yet. Must be read in the
    same coroutine/task that made the call."""
    return _active_provider.get()


def get_provider_preference() -> str:
    """Returns the provider chosen in the settings panel (settings key
    `freja_llm_provider`): "ollama", "auto", "auto_gemini", or "gemini". An unset or
    unrecognised value defaults to "ollama" (Llama only on 192.168.107.15)."""
    preference = (get_api_key("freja_llm_provider") or "").strip().lower()
    return preference if preference in VALID_PREFERENCES else PROVIDER_OLLAMA


def _require_gemini_fallback(ollama_err: Exception):
    """Raises with a clear message if there is no Gemini key to fall back to;
    otherwise just logs the Ollama failure and lets the caller retry against Gemini."""
    if not gemini_client.get_gemini_api_key():
        raise Exception(
            f"No LLM provider available: Ollama request failed ({ollama_err}) and no "
            "Gemini API key is configured."
        ) from ollama_err
    logger.warning(f"Ollama request failed, falling back to Gemini: {ollama_err}")


class ToolsAlreadyExecutedError(Exception):
    """Raised by a tool loop that fails AFTER at least one tool has run.

    Failing over would replay the whole conversation on the other provider, which then calls
    the same tools again - a duplicate Instagram post, calendar event or git commit (#44).
    _dispatch never fails over on this error; it surfaces to the caller instead."""

    def __init__(self, message: str, executed_tools=None):
        super().__init__(message)
        self.executed_tools = list(executed_tools or [])


async def _dispatch(operation: str, call_ollama, call_gemini):
    """Runs the request against the configured provider and records which one served it.

    In "auto" (Ollama first) an Ollama failure is logged and retried against Gemini.
    In "auto_gemini" (Gemini first) a Gemini failure is logged and retried against Ollama.
    In the pinned modes the failure surfaces to the caller instead: quietly answering from
    the other engine would contradict an explicit choice, and the admin portal's red
    indicator is what explains the failure."""
    preference = get_provider_preference()

    if preference == PROVIDER_GEMINI:
        result = await call_gemini()
        _active_provider.set(PROVIDER_GEMINI)
        return result

    if preference == PROVIDER_AUTO_GEMINI:
        try:
            result = await call_gemini()
            _active_provider.set(PROVIDER_GEMINI)
            return result
        except ToolsAlreadyExecutedError:
            raise
        except Exception as gemini_err:
            from backend.services.gemini_client import scrub_secrets
            logger.warning(f"Gemini request failed, falling back to Ollama: {scrub_secrets(gemini_err)}")
            try:
                result = await call_ollama()
                _active_provider.set(PROVIDER_OLLAMA)
                return result
            except Exception as ollama_err:
                raise Exception(
                    f"No LLM provider available: Gemini request failed ({scrub_secrets(gemini_err)}) and "
                    f"Ollama fallback request failed ({ollama_err})."
                ) from None

    # Default: PROVIDER_AUTO ("auto" - Ollama first) or PROVIDER_OLLAMA
    try:
        result = await call_ollama()
        _active_provider.set(PROVIDER_OLLAMA)
        return result
    except ToolsAlreadyExecutedError:
        raise
    except Exception as ollama_err:
        if preference == PROVIDER_OLLAMA:
            raise Exception(
                f"Ollama {operation} failed and the provider is pinned to Ollama in the "
                f"admin portal, so Gemini was not tried: {ollama_err}"
            ) from ollama_err
        _require_gemini_fallback(ollama_err)
        result = await call_gemini()
        _active_provider.set(PROVIDER_GEMINI)
        return result


async def generate_text(prompt: str, system_instruction: str = "",
                         temperature: float = 0.2, timeout: float = 60.0,
                         max_tokens: int = 2048) -> str:
    """Plain single-turn text generation, routed by the configured provider preference.
    Records the serving provider (see get_active_provider). `max_tokens` is forwarded to
    both providers so a caller with a long expected reply (e.g. a full audit report) can
    raise it - previously Ollama silently capped every text reply at 800 tokens with no way
    for a caller to ask for more, and Gemini had no cap at all (unbounded cost)."""
    return await _dispatch(
        "text generation",
        lambda: ollama_client.generate_text(prompt, system_instruction, temperature, timeout, max_tokens),
        lambda: gemini_client.generate_text(prompt, system_instruction, temperature, timeout, max_tokens),
    )


async def generate_json(prompt: str, schema: dict = None, system_instruction: str = "",
                         temperature: float = 0.3, max_tokens: int = 3000,
                         timeout: float = 60.0) -> dict:
    """JSON-constrained generation, routed by the configured provider preference.
    `schema` uses Gemini's responseSchema dialect (uppercase types) - ollama_client
    translates it for Ollama's `format` field. Pass schema=None for freeform JSON.
    Records the serving provider (see get_active_provider)."""
    return await _dispatch(
        "JSON generation",
        lambda: ollama_client.generate_json(
            prompt, schema, system_instruction, temperature, max_tokens, timeout
        ),
        lambda: gemini_client.generate_json(
            prompt, schema, system_instruction, temperature, max_tokens, timeout
        ),
    )


async def check_providers(timeout: float = 6.0) -> dict:
    """Probes both providers (concurrently) and reports what the admin portal's indicator
    needs: the operator's preference, each provider's reachability, and which provider
    would actually serve a request right now - `active` is None when the preference
    cannot be honoured because the chosen engine (or, in "auto", neither engine) is
    reachable."""
    ollama_status, gemini_status = await asyncio.gather(
        ollama_client.check_health(timeout=timeout),
        gemini_client.check_health(timeout=timeout),
    )

    preference = get_provider_preference()
    if preference == PROVIDER_OLLAMA:
        active = PROVIDER_OLLAMA if ollama_status["ok"] else None
    elif preference == PROVIDER_GEMINI:
        active = PROVIDER_GEMINI if gemini_status["ok"] else None
    elif preference == PROVIDER_AUTO_GEMINI:
        if gemini_status["ok"]:
            active = PROVIDER_GEMINI
        elif ollama_status["ok"]:
            active = PROVIDER_OLLAMA
        else:
            active = None
    elif ollama_status["ok"]:
        active = PROVIDER_OLLAMA
    elif gemini_status["ok"]:
        active = PROVIDER_GEMINI
    else:
        active = None

    return {
        "preference": preference,
        "active": active,
        "providers": {"ollama": ollama_status, "gemini": gemini_status},
    }


# A probe costs one request to the Ollama box plus one to Google, and the callers that want
# it sit on the request path: the chat proxy describes the setup in every system prompt, and
# the admin portal polls on a timer. Sharing one result for a few seconds keeps a chat turn
# from paying for two extra round-trips before generation has even started.
STATUS_CACHE_TTL_SECONDS = 10.0
_status_cache = {"expires_at": 0.0, "payload": None}


async def get_provider_status(max_age: float = STATUS_CACHE_TTL_SECONDS) -> dict:
    """check_providers() behind that shared cache. `max_age=0` forces a fresh probe (used
    right after settings are saved, when the cached answer is known to be stale); the fresh
    result then becomes the cached one for everyone else."""
    now = time.monotonic()
    if _status_cache["payload"] is not None and max_age > 0 and now < _status_cache["expires_at"]:
        return _status_cache["payload"]

    payload = await check_providers()
    _status_cache["payload"] = payload
    _status_cache["expires_at"] = now + STATUS_CACHE_TTL_SECONDS
    return payload
