"""Regression tests: the web agent SSRF guard must also cover redirect hops, WebSockets and
the page the browser finally lands on (Playwright only routes the first URL of a redirect
chain and never routes WebSocket traffic)."""

import asyncio

import pytest

import backend.services.web_agent_service as was


class FakeResponse:
    def __init__(self, status, location=None):
        self.status = status
        self.headers = {"location": location} if location else {}


class FakeRequest:
    def __init__(self, url):
        self.url = url


class FakeRoute:
    """Minimal stand-in for playwright Route: serves canned responses per URL."""

    def __init__(self, url, responses):
        self.request = FakeRequest(url)
        self._responses = responses
        self.aborted = None
        self.fulfilled = None
        self.fetched = []

    async def fetch(self, url=None, max_redirects=None):
        assert max_redirects == 0, "redirects must never be followed blindly"
        target = url or self.request.url
        self.fetched.append(target)
        return self._responses[target]

    async def abort(self, reason):
        self.aborted = reason

    async def fulfill(self, response):
        self.fulfilled = response


@pytest.fixture
def only_public_example(monkeypatch):
    async def fake_assert(url):
        if "public.example" not in url:
            raise ValueError(f"Blocked: {url}")

    monkeypatch.setattr(was, "assert_public_url", fake_assert)


def _run(coro):
    return asyncio.run(coro)


def test_redirect_to_private_host_is_aborted(only_public_example):
    route = FakeRoute(
        "https://public.example/r",
        {"https://public.example/r": FakeResponse(302, "http://192.168.107.15:11434/api/tags")},
    )
    _run(was.WebAgentService()._guard_route(route))
    assert route.aborted == "blockedbyclient"
    assert route.fulfilled is None


def test_multi_hop_redirect_to_private_host_is_aborted(only_public_example):
    route = FakeRoute(
        "https://public.example/a",
        {
            "https://public.example/a": FakeResponse(302, "/b"),
            "https://public.example/b": FakeResponse(301, "http://localhost:8888/api/keys"),
        },
    )
    _run(was.WebAgentService()._guard_route(route))
    assert route.aborted == "blockedbyclient"
    assert route.fetched == ["https://public.example/a", "https://public.example/b"]


def test_public_redirect_and_plain_responses_pass(only_public_example):
    redirect = FakeResponse(302, "/landing")
    route = FakeRoute(
        "https://public.example/a",
        {"https://public.example/a": redirect, "https://public.example/landing": FakeResponse(200)},
    )
    _run(was.WebAgentService()._guard_route(route))
    assert route.aborted is None
    assert route.fulfilled is redirect

    ok = FakeResponse(200)
    plain = FakeRoute("https://public.example/x", {"https://public.example/x": ok})
    _run(was.WebAgentService()._guard_route(plain))
    assert plain.fulfilled is ok


def test_websockets_are_closed():
    class FakeWS:
        url = "ws://127.0.0.1:8888/"
        closed = None

        async def close(self, code=None, reason=None):
            self.closed = code

    ws = FakeWS()
    _run(was.WebAgentService()._block_websocket(ws))
    assert ws.closed == 1008


def test_page_landing_on_private_host_is_left_and_refused(only_public_example):
    class FakePage:
        url = "http://127.0.0.1:8888/api/keys"
        visited = []

        async def goto(self, url):
            self.visited.append(url)
            self.url = url

    page = FakePage()
    with pytest.raises(ValueError):
        _run(was.WebAgentService()._assert_page_is_public(page))
    assert page.visited == ["about:blank"]
