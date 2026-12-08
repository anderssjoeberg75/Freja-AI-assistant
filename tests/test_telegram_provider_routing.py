"""Tests for routing the Telegram bot's tool-calling loop through llm_client.

The Telegram bot must obey the freja_llm_provider selector (auto/ollama/gemini) for its
Python-side tool calling, exactly as the main HUD chat already does. These tests cover the
new Ollama arm: the Gemini->Ollama tool-schema translator, the low-level chat_with_tools
helper, the history translation, and the tool loop (execution + authorization gate).
"""

import pytest

from backend.services import ollama_client
import backend.services.telegram_service as tg


# Task 1: Gemini functionDeclarations -> Ollama OpenAI-style tools

def test_gemini_tools_to_ollama_lowercases_types_and_wraps_functions():
    decls = [{
        "name": "get_steps",
        "description": "Gets step count",
        "parameters": {
            "type": "OBJECT",
            "properties": {"days": {"type": "INTEGER"}},
            "required": ["days"],
        },
    }]

    out = ollama_client.gemini_tools_to_ollama(decls)

    assert out == [{
        "type": "function",
        "function": {
            "name": "get_steps",
            "description": "Gets step count",
            "parameters": {
                "type": "object",
                "properties": {"days": {"type": "integer"}},
                "required": ["days"],
            },
        },
    }]


def test_gemini_tools_to_ollama_defaults_missing_parameters():
    out = ollama_client.gemini_tools_to_ollama([{"name": "ping", "description": "p"}])
    assert out[0]["function"]["parameters"] == {"type": "object", "properties": {}}


# Task 2: low-level chat_with_tools

@pytest.mark.asyncio
async def test_chat_with_tools_sends_tools_and_returns_message(monkeypatch):
    captured = {}

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None, **k):
            captured["url"] = url
            captured["payload"] = json

            class R:
                status_code = 200

                def raise_for_status(self):
                    pass

                def json(self):
                    return {"message": {"role": "assistant", "content": "hej"}}

            return R()

    monkeypatch.setattr(ollama_client, "shared_client", FakeClient)

    tools = [{"type": "function", "function": {
        "name": "x", "description": "d", "parameters": {"type": "object", "properties": {}}}}]
    msg = await ollama_client.chat_with_tools([{"role": "user", "content": "hi"}], tools)

    assert msg == {"role": "assistant", "content": "hej"}
    assert captured["payload"]["tools"] == tools
    assert captured["payload"]["stream"] is False
    assert captured["url"].endswith("/v1/chat/completions")


# Task 3: history translation + tool loop

def test_contents_to_ollama_messages_maps_roles():
    contents = [
        {"role": "user", "parts": [{"text": "hej"}]},
        {"role": "model", "parts": [{"text": "svar"}]},
    ]

    msgs = tg._gemini_contents_to_ollama_messages(contents, "SYS")

    assert msgs == [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "hej"},
        {"role": "assistant", "content": "svar"},
    ]


@pytest.mark.asyncio
async def test_ollama_loop_executes_tool_then_returns_text(monkeypatch):
    chat_msgs = iter([
        {"role": "assistant", "content": "",
         "tool_calls": [{"function": {"name": "get_steps", "arguments": {"days": 1}}}]},
        {"role": "assistant", "content": "Du gick 5000 steg."},
    ])

    async def fake_chat(messages, tools, **k):
        return next(chat_msgs)

    executed = []

    async def fake_execute(name, args, progress_callback=None):
        executed.append((name, args))
        return {"steps": 5000}

    monkeypatch.setattr(ollama_client, "chat_with_tools", fake_chat)
    monkeypatch.setattr(tg, "execute_tool", fake_execute)
    monkeypatch.setattr("backend.routes.tools.is_tool_execution_authorized", lambda n, a: True)

    contents = [{"role": "user", "parts": [{"text": "hur manga steg gick jag?"}]}]
    reply = await tg._telegram_tool_loop_ollama(contents, "SYS")

    assert reply == "Du gick 5000 steg."
    assert executed == [("get_steps", {"days": 1})]


@pytest.mark.asyncio
async def test_ollama_loop_denies_unauthorized_tool(monkeypatch):
    chat_msgs = iter([
        {"role": "assistant", "content": "",
         "tool_calls": [{"function": {"name": "system_update", "arguments": {}}}]},
        {"role": "assistant", "content": "Det tillats inte."},
    ])

    async def fake_chat(messages, tools, **k):
        return next(chat_msgs)

    executed = []

    async def fake_execute(name, args, progress_callback=None):
        executed.append(name)
        return {}

    monkeypatch.setattr(ollama_client, "chat_with_tools", fake_chat)
    monkeypatch.setattr(tg, "execute_tool", fake_execute)
    monkeypatch.setattr("backend.routes.tools.is_tool_execution_authorized", lambda n, a: False)

    contents = [{"role": "user", "parts": [{"text": "uppdatera dig"}]}]
    reply = await tg._telegram_tool_loop_ollama(contents, "SYS")

    assert reply == "Det tillats inte."
    assert executed == []


@pytest.mark.asyncio
async def test_ollama_loop_accepts_json_string_arguments(monkeypatch):
    chat_msgs = iter([
        {"role": "assistant", "content": "",
         "tool_calls": [{"function": {"name": "get_steps", "arguments": '{"days": 7}'}}]},
        {"role": "assistant", "content": "klart"},
    ])

    async def fake_chat(messages, tools, **k):
        return next(chat_msgs)

    seen = []

    async def fake_execute(name, args, progress_callback=None):
        seen.append(args)
        return {"ok": True}

    monkeypatch.setattr(ollama_client, "chat_with_tools", fake_chat)
    monkeypatch.setattr(tg, "execute_tool", fake_execute)
    monkeypatch.setattr("backend.routes.tools.is_tool_execution_authorized", lambda n, a: True)

    await tg._telegram_tool_loop_ollama([{"role": "user", "parts": [{"text": "x"}]}], "SYS")

    assert seen == [{"days": 7}]


# Regression: updates must be acknowledged with Telegram before any tool runs, otherwise a
# tool that restarts Freja (system_update) gets the same message re-delivered on every start.

def test_worker_acknowledges_updates_before_processing(monkeypatch):
    import asyncio
    import contextlib

    calls = []

    class FakeResp:
        status_code = 200

        def __init__(self, payload):
            self._payload = payload

        def json(self):
            return self._payload

    class FakeClient:
        async def get(self, url, params=None, timeout=None):
            calls.append(dict(params or {}))
            if len(calls) == 1:
                return FakeResp({"result": [
                    {"update_id": 41, "message": {"chat": {"id": 999}, "text": "uppdatera dig"}},
                    {"update_id": 42, "message": {"chat": {"id": 999}, "text": "hej"}},
                ]})
            if len(calls) == 2:
                return FakeResp({"result": []})
            raise asyncio.CancelledError()

    @contextlib.asynccontextmanager
    async def fake_shared_client():
        yield FakeClient()

    processed_after_ack = []
    monkeypatch.setattr(tg, "shared_client", fake_shared_client)
    monkeypatch.setattr(tg, "get_telegram_config", lambda: ("TOKEN", "12345"))
    monkeypatch.setattr(
        tg, "recent_messages",
        type("L", (list,), {"append": lambda self, m: processed_after_ack.append(len(calls))})(),
    )

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(tg.telegram_worker_loop())

    # Call 1 = long poll, call 2 = acknowledgement with offset past the last update.
    assert calls[1] == {"offset": 43, "timeout": 0}
    # Messages are only handled after the acknowledgement went out.
    assert processed_after_ack and all(n >= 2 for n in processed_after_ack)
    # The next long poll continues after the batch.
    assert calls[2]["offset"] == 43
