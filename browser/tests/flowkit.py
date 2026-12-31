"""Small helpers for the Firefox tests of the Control window over simulated services."""

import secrets
import socket
import threading
from contextlib import contextmanager

import uvicorn

from acquire import service as acquire_service
from acquire.samples import SampleBook
from acquire.tests.memory_redis import MemoryRedis
from beamline_server import application
from examples import fixture_app
from test_browser import until
from test_windows import Beamline

LIMITS = {"piezo_x": (-65000.0, 5000.0), "piezo_y": (-5000.0, 5000.0), "piezo_z": (0.0, 10000.0), "stage_x": (-50.0, 50.0), "stage_y": (-50.0, 50.0), "stage_z": (-25.0, 25.0)}


class Page:
    def __init__(self, firefox, beamline, book):
        self.firefox, self.beamline, self.book = firefox, beamline, book

    def js(self, code, *args):
        return self.firefox("ExecuteScript", dict(script=code, args=args, newSandbox=True, sandbox="default"))["value"]

    def press(self, text, dialog=None):
        find = """const b=[...document.querySelectorAll('button')].find(b => !b.disabled && b.offsetParent &&
            (b.textContent.trim() === arguments[0] || b.getAttribute('aria-label') === arguments[0]));"""
        until(lambda: self.js(find + "return !!b", text))
        self.js(find + "setTimeout(() => b.click())", text)
        if dialog:
            until(self.alert)
            assert dialog in self.firefox("GetAlertText", {})["value"]
            self.firefox("AcceptAlert", {})

    def alert(self):
        try:
            self.firefox("GetAlertText", {})
            return True
        except AssertionError:
            return False

    def shows(self, text):
        return self.js("return document.body.innerText.includes(arguments[0])", text)

    def choose(self, label, option):
        self.js("""const s=document.querySelector(`[aria-label="${arguments[0]}"]`);
            const o=[...s.options].find(o => o.textContent.startsWith(arguments[1]));
            setTimeout(() => { s.value=o.value; s.dispatchEvent(new Event('change',{bubbles:true})); });""", label, option)

    def ctrl(self, *letters):
        self.firefox("PerformActions", {"actions": [{"type": "key", "id": "keys", "actions": [
            {"type": "keyDown", "value": "\ue009"}, *({"type": kind, "value": c} for c in letters for kind in ("keyDown", "keyUp")),
            {"type": "keyUp", "value": "\ue009"}]}]})

    def type_keys(self, text):
        self.firefox("PerformActions", {"actions": [{"type": "key", "id": "keys", "actions": [
            {"type": kind, "value": c} for c in text for kind in ("keyDown", "keyUp")]}]})

    def paste(self, text):
        """Paste cells into the import's paste field, as from a spreadsheet."""
        self.js("""const t=document.createElement('textarea'); t.id='sheet'; t.value=arguments[0]; document.body.append(t); t.focus();""", text)
        self.ctrl("a", "c")
        self.js("document.getElementById('sheet').remove(); document.querySelector('[aria-label=\"Paste cells\"]').focus()")
        self.ctrl("v")

    def samples(self):
        return {s["name"]: s for s in self.book.read(fresh=True)["samples"]}


@contextmanager
def control_window(monkeypatch, tmp_path, firefox, width=1440, height=900):
    monkeypatch.setenv("SMI_BROWSER_CACHE_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(acquire_service, "read_limits", lambda camera: LIMITS)
    app, _ = fixture_app(monkeypatch, secrets.token_hex(16), application)
    beamline = Beamline(monkeypatch)
    book = beamline.service.bookmarks = SampleBook(MemoryRedis())
    app.state.acquisition = beamline.service
    page = Page(firefox, beamline, book)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        worker.start()
        try:
            until(lambda: server.started)
            firefox("SetWindowRect", dict(width=width, height=height))
            firefox("Navigate", {"url": f"http://127.0.0.1:{sock.getsockname()[1]}/browser?window=control"})
            until(lambda: page.shows("Cameras and sample position"))
            yield page
        except BaseException:
            print(page.js("return document.body.innerText")[:3000])
            raise
        finally:
            server.should_exit = True
            worker.join(12)
