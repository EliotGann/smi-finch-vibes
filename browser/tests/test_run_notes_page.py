"""The notes of a scan in the Analysis window: a small section, only for a scan that has notes."""

import base64
import os
from pathlib import Path
import secrets
import socket
import threading

from beamline_server import application
from examples import DataFrameClient, Stream, fixture_app
from test_browser import firefox, until  # noqa: F401 - pytest fixture
from test_run_notes import START, TABLE


def test_a_scan_with_notes_shows_them_and_one_without_does_not(monkeypatch, tmp_path, firefox):  # noqa: F811
    monkeypatch.setenv("SMI_BROWSER_CACHE_DIR", str(tmp_path / "data"))
    app, ws = fixture_app(monkeypatch, secrets.token_hex(16), application)
    ws.catalog["fixture-a"]["user_notes"] = Stream(internal=DataFrameClient(TABLE))
    ws.catalog["fixture-a"].metadata["start"]["user_notes"] = START["user_notes"]

    def js(code, *args):
        return firefox("ExecuteScript", dict(script=code, args=args, newSandbox=True, sandbox="default"))["value"]

    def shows(text):
        return js("return document.body.innerText.includes(arguments[0])", text)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        home = f"http://127.0.0.1:{sock.getsockname()[1]}/browser"
        server = uvicorn_server(app, sock)
        until(lambda: server.started)
        firefox("SetWindowRect", dict(width=1400, height=900))
        firefox("Navigate", {"url": f"{home}?window=analysis#run=fixture-b"})
        until(lambda: js("return document.querySelectorAll('.image-workbench').length") == 1)
        assert not js("return document.querySelectorAll('.run-notes').length")
        firefox("Navigate", {"url": f"{home}?window=analysis&again=1#run=fixture-a"})
        until(lambda: shows("Notes kept with this scan: condition -0.5 V · 2 remarks"))
        js("document.querySelector('.run-notes summary').click()")
        until(lambda: shows("changed the condition to -0.8 V") and shows("ended the condition"))
        text = js("return document.querySelector('.run-notes').innerText")
        assert "Condition at the start: -0.5 V" in text and "started the syringe pump" in text and "before the scan" in text
        assert "film delaminated now" in text and "(no name)" not in text
        if folder := os.environ.get("FINCH_SCREENSHOTS"):
            Path(folder, "run-notes.png").write_bytes(base64.b64decode(firefox("TakeScreenshot", {"full": False})["value"]))


def uvicorn_server(app, sock):
    import uvicorn

    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True).start()
    return server
