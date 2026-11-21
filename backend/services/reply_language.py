"""Single source of truth for the language Freja answers the user in.

Every surface (HUD chat, Android /converse, Telegram, PT coach briefings, learning notes,
code-audit reports, Antigravity coding help, the backend status block) reads this one
setting instead of hard-coding "in Swedish" / "in English" in its own prompt. Before this
module the surfaces disagreed - the HUD answered in English while Telegram and the audit
reports answered in Swedish, and converse_service asked for both in the same file.

The setting is the `freja_reply_language` key in the API-key store (editable in the HUD's
Settings). Supported values: "en" (default) and "sv".
"""

import logging

from backend.database import get_api_key

logger = logging.getLogger("freja.reply_language")

REPLY_LANGUAGE_KEY = "freja_reply_language"
DEFAULT_REPLY_LANGUAGE = "en"
SUPPORTED_LANGUAGES = {"en": "English", "sv": "Swedish"}


def get_reply_language() -> str:
    """Returns the configured reply language code ("en" or "sv")."""
    try:
        value = (get_api_key(REPLY_LANGUAGE_KEY) or "").strip().lower()
    except Exception as e:  # DB unavailable during startup - fall back to the default.
        logger.warning("Could not read %s, using default '%s': %s", REPLY_LANGUAGE_KEY, DEFAULT_REPLY_LANGUAGE, e)
        return DEFAULT_REPLY_LANGUAGE
    return value if value in SUPPORTED_LANGUAGES else DEFAULT_REPLY_LANGUAGE


def reply_language_name() -> str:
    """Returns the English name of the reply language, for use inside prompts."""
    return SUPPORTED_LANGUAGES[get_reply_language()]


def reply_language_directive() -> str:
    """A one-sentence instruction to append to a system prompt."""
    name = reply_language_name()
    return f"Always answer in {name}, whatever language the user writes or speaks in."
