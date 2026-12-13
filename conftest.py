"""Keep regression tests offline while allowing explicit HTTP mock transports."""
import httpx
import pytest


@pytest.fixture(autouse=True)
def disable_live_http(monkeypatch):
    def deny(*args, **kwargs):
        raise AssertionError("Use a mocked HTTP transport in regression tests")

    async def deny_async(*args, **kwargs):
        deny(*args, **kwargs)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", deny)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", deny_async)
