"""The data reading login of the Analysis window, in Firefox, with stand-ins for Microsoft and Tiled."""

from concurrent.futures import CancelledError
import base64
import os
from pathlib import Path
import secrets
import socket
import threading
from types import SimpleNamespace

from smi_browser import auth
import uvicorn

from beamline_server import application
from examples import fixture_app
from test_browser import firefox, until  # noqa: F401 - pytest fixture
from test_windows import Beamline


def test_log_in_to_read_data(monkeypatch, tmp_path, firefox):  # noqa: F811
    monkeypatch.setenv("SMI_BROWSER_CACHE_DIR", str(tmp_path / "data"))
    app, ws = fixture_app(monkeypatch, secrets.token_hex(16), application)
    app.state.acquisition = Beamline(monkeypatch).service
    ws.reset = lambda: setattr(ws, "who", None)  # keeps the example catalog
    who, answers = {"user": None}, []

    def begin(_):
        return SimpleNamespace(verification_uri="/browser?signin", user_code="WXYZ-9876", close=lambda: None)

    def poll(_, cancel):
        while not answers:
            if cancel.wait(0.05):
                raise CancelledError
        answer = answers.pop()
        if isinstance(answer, Exception):
            raise answer
        return {}, answer
    monkeypatch.setattr(auth, "tiled_whoami", lambda _: who["user"])
    monkeypatch.setattr(auth, "begin_login", begin)
    monkeypatch.setattr(auth, "poll_login", poll)
    monkeypatch.setattr(auth, "remember_login", lambda *_: who.update(user="reader"))
    monkeypatch.setattr(auth, "tiled_logout", lambda _: who.update(user=None))

    def js(code, *args):
        return firefox("ExecuteScript", dict(script=code, args=args, newSandbox=True, sandbox="default"))["value"]

    def shows(text):
        return js("return document.body.innerText.includes(arguments[0])", text)

    def click(text):
        """A real click, because the browser opens no window for a scripted one."""
        find = "const b=[...document.querySelectorAll('button')].find(b => !b.disabled && b.textContent.trim().startsWith(arguments[0]));"
        until(lambda: js(find + "return !!b", text))
        x, y = js(find + "const r=b.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2].map(Math.round)", text)
        firefox("PerformActions", {"actions": [{"type": "pointer", "id": "mouse", "parameters": {"pointerType": "mouse"}, "actions": [
            {"type": "pointerMove", "x": x, "y": y}, {"type": "pointerDown", "button": 0}, {"type": "pointerUp", "button": 0}]}]})

    def shot(name):
        if folder := os.environ.get("FINCH_SCREENSHOTS"):
            Path(folder, name + ".png").write_bytes(base64.b64decode(firefox("TakeScreenshot", {"full": False})["value"]))

    def windows():
        return set(firefox("GetWindowHandles", {}))

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        worker.start()
        try:
            until(lambda: server.started)
            firefox("SetWindowRect", dict(width=1500, height=900))
            firefox("Navigate", {"url": f"http://127.0.0.1:{sock.getsockname()[1]}/browser?window=analysis"})
            click("Log in to read data…")
            assert not js("return !!document.querySelector('.status-bar')")
            until(lambda: shows("Taking data has its own login, in Control"))
            shot("reading-login")
            main, before = firefox("GetWindowHandle", {})["value"], windows()

            # Refused, then cancelled, then signed in: each time the window opens and closes with the login.
            for answer, result in ((auth.LoginError("Microsoft sign-in was declined."), "was declined"), (None, "Cancelled."), ("reader", None)):
                click("Log in…")
                popup = until(lambda: next(iter(windows() - before), None))
                firefox("SwitchToWindow", {"handle": popup})
                until(lambda: shows("WXYZ-9876") and shows("Data reading login"))
                shot("reading-popup")
                firefox("SwitchToWindow", {"handle": main})
                until(lambda: shows("Signing in…"))
                answers.append(answer) if answer else click("Cancel")
                until(lambda: windows() == before)
                if result:
                    until(lambda: shows(result))
            until(lambda: shows("Reading data as reader"))
            click("Reading data as")
            until(lambda: shows("log out when you leave"))
            shot("reading-in")
            click("Log out of data reading")
            until(lambda: shows("Log in to read data…"))
        except BaseException:
            print(js("return document.body.innerText")[:2000])
            shot("failure")
            raise
        finally:
            answers.append("reader")
            server.should_exit = True
            worker.join(12)
