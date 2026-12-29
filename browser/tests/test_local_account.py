import os
import socket
import threading

import httpx
import pytest
import uvicorn

import launch
import local_account
from examples import fixture_app


@pytest.fixture
def server(monkeypatch):
    app, _ = fixture_app(monkeypatch, "the-key")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        running = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        worker = threading.Thread(target=running.run, kwargs={"sockets": [sock]}, daemon=True)
        worker.start()
        port = sock.getsockname()[1]
        assert launch.wait_for(lambda: launch.opened(port) == 0, 10)
        yield port
        running.should_exit = True
        worker.join(10)


def ask(port, **headers):
    return httpx.post(f"http://127.0.0.1:{port}/api/claim", headers=headers)


def test_the_same_account_unlocks_by_itself(server):
    reply = ask(server, **{"X-Finch": "open"})
    assert reply.json() == {"key": "the-key"} and "access-control-allow-origin" not in reply.headers
    assert launch.opened(server) == 1


def test_another_account_or_another_site_does_not(server, monkeypatch):
    assert ask(server).status_code == 403
    assert ask(server, **{"X-Finch": "open", "Host": f"evil.example:{server}"}).status_code == 403
    preflight = httpx.options(f"http://127.0.0.1:{server}/api/claim", headers={
        "Origin": "https://evil.example", "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "x-finch"})
    assert preflight.status_code == 405 and "access-control-allow-headers" not in preflight.headers
    other = os.getuid() + 1
    monkeypatch.setattr(os, "getuid", lambda: other)
    assert ask(server, **{"X-Finch": "open"}).status_code == 403
    assert launch.opened(server) == 0


def test_an_unknown_connection_has_no_owner(tmp_path):
    assert local_account.connection_owner(1, 2) is None
    assert local_account.connection_owner(1, 2, tmp_path / "missing") is None
