"""Regression tests: the web agent SSRF guard must also cover redirect hops, WebSockets and
the page the browser finally lands on (Playwright only routes the first URL of a redirect
chain and never routes WebSocket traffic)."""

import asyncio

import pytest

import backend.services.web_agent_service as was


class FakeRequest:
    def __init__(self, url, navigation=False):
        self.url = url
        self.method = "GET"
        self.headers = {"user-agent": "test"}
        self.post_data_buffer = None
        self._nav = navigation

    def is_navigation_request(self):
        return self._nav


class FakeRoute:
    """Minimal stand-in for playwright Route."""

    def __init__(self, url, navigation=False):
        self.request = FakeRequest(url, navigation)
        self.aborted = None
        self.fulfilled = None

    async def abort(self, reason):
        self.aborted = reason

    async def fulfill(self, status=None, headers=None, body=None):
        self.fulfilled = {"status": status, "headers": headers, "body": body}


@pytest.fixture
def only_public_example(monkeypatch):
    async def fake_assert(url):
        if "public.example" not in url:
            raise ValueError(f"Blocked: {url}")

    monkeypatch.setattr(was, "assert_public_url", fake_assert)


@pytest.fixture
def canned(monkeypatch):
    """Replaces the pinned network fetch with canned responses; records fetched URLs."""
    responses, fetched = {}, []

    async def fake_fetch(url, method="GET", headers=None, body=None):
        fetched.append(url)
        status, location = responses[url]
        hdrs = [("location", location)] if location else [("content-type", "text/html")]
        return was.PinnedResponse(status, hdrs, b"body:" + url.encode())

    monkeypatch.setattr(was, "pinned_fetch", fake_fetch)
    return responses, fetched


def _run(coro):
    return asyncio.run(coro)


def test_redirect_to_private_host_is_aborted(only_public_example, canned):
    responses, _ = canned
    responses["https://public.example/r"] = (302, "http://192.168.107.15:11434/api/tags")
    route = FakeRoute("https://public.example/r")
    _run(was.WebAgentService()._guard_route(route))
    assert route.aborted == "blockedbyclient"
    assert route.fulfilled is None


def test_multi_hop_redirect_to_private_host_is_aborted(only_public_example, canned):
    responses, fetched = canned
    responses["https://public.example/a"] = (302, "/b")
    responses["https://public.example/b"] = (301, "http://localhost:8888/api/keys")
    route = FakeRoute("https://public.example/a")
    _run(was.WebAgentService()._guard_route(route))
    assert route.aborted == "blockedbyclient"
    assert fetched == ["https://public.example/a", "https://public.example/b"]


def test_public_redirect_and_plain_responses_pass(only_public_example, canned):
    responses, fetched = canned
    responses["https://public.example/a"] = (302, "/landing")
    responses["https://public.example/landing"] = (200, None)
    route = FakeRoute("https://public.example/a")
    _run(was.WebAgentService()._guard_route(route))
    assert route.aborted is None
    # Sub-resource: the validated chain is followed server-side over pinned connections.
    assert route.fulfilled["status"] == 200
    assert route.fulfilled["body"] == b"body:https://public.example/landing"

    responses["https://public.example/x"] = (200, None)
    plain = FakeRoute("https://public.example/x")
    _run(was.WebAgentService()._guard_route(plain))
    assert plain.fulfilled["status"] == 200


def test_navigation_redirect_becomes_a_new_routed_navigation(only_public_example, canned):
    responses, fetched = canned
    responses["https://public.example/a"] = (302, "/next?x=1&y=<2>")
    route = FakeRoute("https://public.example/a", navigation=True)
    _run(was.WebAgentService()._guard_route(route))
    # The browser is not handed the 3xx (it would follow it unrouted, resolving DNS itself).
    assert fetched == ["https://public.example/a"]
    assert route.fulfilled["status"] == 200
    body = route.fulfilled["body"].decode()
    assert "https://public.example/next?x=1&amp;y=&lt;2&gt;" in body
    assert "<2>" not in body


def test_pinned_fetch_connects_to_the_validated_ip(monkeypatch):
    """The connection goes to the IP that passed the check; Host/SNI carry the hostname (#123)."""
    import httpx

    calls = {"resolve": 0}

    def fake_getaddrinfo(host, port, *a, **kw):
        calls["resolve"] += 1
        return [(2, 1, 6, "", ("93.184.216.34", 0))]

    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["host"] = request.headers.get("host")
        seen["sni"] = request.extensions.get("sni_hostname")
        return httpx.Response(200, headers={"content-type": "text/plain", "set-cookie": "a=1"}, content=b"ok")

    monkeypatch.setattr(was.socket, "getaddrinfo", fake_getaddrinfo)
    monkeypatch.setattr(was, "_PINNED_TRANSPORT", httpx.MockTransport(handler))
    res = _run(was.pinned_fetch("https://rebind.example/path?q=1", "GET", {"Cookie": "s=1", "Host": "evil"}))
    assert res.status == 200 and res.body == b"ok"
    assert seen["url"] == "https://93.184.216.34/path?q=1"
    assert seen["host"] == "rebind.example"
    assert seen["sni"] == "rebind.example"
    assert calls["resolve"] == 1


def test_pinned_fetch_refuses_hosts_with_any_private_address(monkeypatch):
    def fake_getaddrinfo(host, port, *a, **kw):
        return [(2, 1, 6, "", ("93.184.216.34", 0)), (2, 1, 6, "", ("192.168.107.15", 0))]

    monkeypatch.setattr(was.socket, "getaddrinfo", fake_getaddrinfo)
    with pytest.raises(ValueError):
        _run(was.pinned_fetch("http://rebind.example/"))
    with pytest.raises(ValueError):
        _run(was.pinned_fetch("http://127.0.0.1:8888/api/keys"))
    with pytest.raises(ValueError):
        _run(was.pinned_fetch("http://router.local/"))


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
