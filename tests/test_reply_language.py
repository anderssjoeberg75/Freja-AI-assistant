"""The shared reply-language setting (backend/services/reply_language.py)."""

import pytest

from backend.database import get_api_key, set_api_key, clear_api_key_cache
from backend.services import reply_language
from backend.services.reply_language import (
    REPLY_LANGUAGE_KEY,
    get_reply_language,
    reply_language_directive,
    reply_language_name,
)


@pytest.fixture
def restore_language():
    original = get_api_key(REPLY_LANGUAGE_KEY)
    yield
    set_api_key(REPLY_LANGUAGE_KEY, original or "")
    clear_api_key_cache()


def test_defaults_to_english_when_unset_or_invalid(restore_language):
    for value in ("", "klingon", "  "):
        set_api_key(REPLY_LANGUAGE_KEY, value)
        clear_api_key_cache()
        assert get_reply_language() == "en"
        assert reply_language_name() == "English"


def test_swedish_setting_is_used(restore_language):
    set_api_key(REPLY_LANGUAGE_KEY, " SV ")
    clear_api_key_cache()
    assert get_reply_language() == "sv"
    assert reply_language_directive() == "Always answer in Swedish, whatever language the user writes or speaks in."


def test_db_failure_falls_back_to_default(monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("database locked")
    monkeypatch.setattr(reply_language, "get_api_key", boom)
    assert get_reply_language() == "en"


def test_backend_status_block_follows_setting(restore_language):
    from backend.services import system_context
    set_api_key(REPLY_LANGUAGE_KEY, "sv")
    clear_api_key_cache()
    block = system_context.build_backend_context_block({"providers": {}}, {}, "Windows")
    assert "in Swedish, and name the engine" in block
    set_api_key(REPLY_LANGUAGE_KEY, "en")
    clear_api_key_cache()
    block = system_context.build_backend_context_block({"providers": {}}, {}, "Windows")
    assert "in English, and name the engine" in block
