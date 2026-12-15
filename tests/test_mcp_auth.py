import asyncio

import pytest

from freefall import mcp

TOKEN = "t" * 40


def make_app(monkeypatch, token=TOKEN):
    monkeypatch.setenv("FREEFALL_MCP_TOKEN", token)
    return mcp.build(http=True).streamable_http_app()


def scope(headers, kind="http"):
    return {
        "type": kind, "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "path": "/mcp",
        "raw_path": b"/mcp", "query_string": b"", "headers": headers, "scheme": "http",
        "server": ("127.0.0.1", 8766), "client": ("127.0.0.1", 50000),
    }


async def call(app, headers, kind="http"):
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    await app(scope(headers, kind), receive, send)
    return sent


def status(sent):
    return next((m["status"] for m in sent if m["type"] == "http.response.start"), None)


@pytest.mark.parametrize("token", ["", "short", "s" * 31, "has space " + "s" * 30, "\u00e9" * 40, "line\nbreak" + "s" * 30])
def test_http_app_refuses_a_missing_or_weak_token(monkeypatch, token):
    monkeypatch.setenv("FREEFALL_MCP_TOKEN", token)
    with pytest.raises(ValueError, match="FREEFALL_MCP_TOKEN"):
        mcp.build(http=True).streamable_http_app()


def test_http_app_needs_the_variable_to_be_set(monkeypatch):
    monkeypatch.delenv("FREEFALL_MCP_TOKEN", raising=False)
    with pytest.raises(ValueError, match="FREEFALL_MCP_TOKEN"):
        mcp.build(http=True).streamable_http_app()


def test_a_32_character_printable_token_is_accepted(monkeypatch):
    assert make_app(monkeypatch, "k" * 32) is not None


@pytest.mark.parametrize("headers", [
    [],
    [(b"authorization", b"")],
    [(b"authorization", b"Bearer wrong")],
    [(b"authorization", b"Bearer " + b"t" * 39)],
    [(b"authorization", b"Bearer " + TOKEN.encode() + b"x")],
    [(b"authorization", TOKEN.encode())],
    [(b"authorization", b"bearer " + TOKEN.encode())],
    [(b"authorization", b"Basic " + TOKEN.encode())],
    [(b"authorization", b"Bearer " + TOKEN.encode()), (b"authorization", b"Bearer " + TOKEN.encode())],
    [(b"x-authorization", b"Bearer " + TOKEN.encode())],
])
def test_bad_credentials_get_a_401_before_the_app_runs(monkeypatch, headers):
    sent = asyncio.run(call(make_app(monkeypatch), headers))
    assert status(sent) == 401
    start = next(m for m in sent if m["type"] == "http.response.start")
    assert (b"www-authenticate", b"Bearer") in start["headers"]
    assert b"".join(m.get("body", b"") for m in sent) == b""


@pytest.mark.parametrize("name", [b"authorization", b"Authorization"])
def test_the_right_token_gets_past_the_check(monkeypatch, name):
    async def go():
        app = make_app(monkeypatch)
        async with app.router.lifespan_context(app):
            return await call(app, [(name, b"Bearer " + TOKEN.encode())])

    assert status(asyncio.run(go())) not in (None, 401)


def test_only_http_requests_are_checked(monkeypatch):
    sent = asyncio.run(call(make_app(monkeypatch), [], kind="websocket"))
    assert [m["type"] for m in sent] == ["websocket.close"]


@pytest.mark.parametrize("host", ["0.0.0.0", "localhost", "192.168.1.5"])
def test_run_serves_http_on_loopback_only(host):
    with pytest.raises(ValueError, match="127.0.0.1"):
        mcp.run(f"{host}:8766")
