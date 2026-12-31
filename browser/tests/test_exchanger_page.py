"""The sample exchanger in a real Firefox: the banner on every Control page while it moves, the page, and the question after a bar is loaded by hand."""

import secrets
import socket
import threading

import uvicorn

from acquire import exchanger
from acquire.samples import SampleBook
from acquire.tests.memory_redis import MemoryRedis
from beamline_server import application
from examples import fixture_app
from test_browser import firefox, until  # noqa: F401 - pytest fixture
from test_windows import Beamline


def test_exchanger_banner_page_and_homing_question(monkeypatch, tmp_path, firefox):  # noqa: F811
    monkeypatch.setenv("SMI_BROWSER_CACHE_DIR", str(tmp_path / "data"))
    app, _ = fixture_app(monkeypatch, secrets.token_hex(16), application)
    beamline = Beamline(monkeypatch)
    beamline.service.bookmarks = book = SampleBook(MemoryRedis())
    app.state.acquisition = beamline.service
    beamline.service.exchange_notes_book = exchanger.Notes(MemoryRedis())
    ids = [book.edit(dict(op="holder", name=f"Bar {n}"))["holder_id"] for n in (1, 2)]
    for n, hid in enumerate(ids, 1):
        book.edit(dict(op="bar_place", holder_id=hid, place=n))
        book.edit(dict(op="add", name=f"Film {n}", holder_id=hid), "pass-123")
    book.edit(dict(op="mount", holder_id=ids[0], previous=None))
    seen = dict(state="idle", step="", progress=None, slot=1, gripper=0, slots={n: "full" if n < 3 else "empty" for n in range(1, 9)}, safe=True, ready=True,
                why_not="", control=False, homed=True, result=None)
    monkeypatch.setattr(exchanger, "read", lambda: dict(seen))
    beamline.service.exchange_notes().edit(lambda notes: notes.update(stage=dict(by="Ann", at=1.0)))

    def js(code, *args):
        return firefox("ExecuteScript", dict(script=code, args=args, newSandbox=True, sandbox="default"))["value"]

    def press(text):
        find = "const b=[...document.querySelectorAll('button')].find(b => b.textContent.trim() === arguments[0] && b.offsetParent);"
        until(lambda: js(find + "return !!b", text))
        js(find + "setTimeout(() => b.click())", text)

    def asked():
        try:
            return bool(firefox("GetAlertText", {})["value"])
        except AssertionError:
            return False

    def shows(text):
        return js("return document.body.innerText.includes(arguments[0])", text)

    def rail():
        return js("return [...document.querySelectorAll('.page-rail button')].map(b => b.textContent)")

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        home = f"http://127.0.0.1:{sock.getsockname()[1]}/browser"
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True).start()
        until(lambda: server.started)
        firefox("SetWindowRect", dict(width=1440, height=900))
        firefox("Navigate", {"url": f"{home}?window=control"})
        until(lambda: "Sample exchanger" in rail())
        assert not js("return !!document.querySelector('.exchange-banner')")

        # Moving: the banner is on every page, says who comes and goes, and the progress never goes back.
        seen.update(state="returning", step="Move back arm under platform", progress=40, control=True, safe=False)
        until(lambda: shows("The sample exchanger is changing the bar: Bar 1 goes back"))
        banner = lambda: js("const b = document.querySelector('.exchange-banner [role=progressbar]'); return b && Number(b.getAttribute('aria-valuenow'))")
        until(lambda: banner() == 40)
        assert shows("belong to the exchanger")
        seen["progress"] = 30  # a poor reading does not take the bar back
        beamline.service.exchange_time = -float("inf")
        until(lambda: banner() == 40 and shows("Moving the arm under the stage"))
        for page in ("Alignment", "Samples", "Experiment", "Queue"):
            press(page)
            until(lambda: shows("The sample exchanger is changing the bar"))
        assert js("return [...document.querySelectorAll('button')].filter(b => b.textContent.trim() === 'Start').every(b => b.disabled)")

        # Done: one line says that it is safe to run, and the banner goes.
        seen.update(state="idle", step="", progress=100, slot=2, control=False, safe=True, result=dict(count="1", ok=True, reason=""))
        until(lambda: shows("Safe to run: Bar 2 is on the stage."))
        assert book.read()["mounted"] == ids[1]

        # A fault: what happened, where the bar is, and who to ask.
        seen.update(state="fault", step="", progress=60, slot=None, gripper=1, control=True, safe=False, result=dict(count="2", ok=False, reason="grip lost"))
        until(lambda: shows("The sample exchanger stopped while") and shows("Something went wrong: grip lost") and shows("Ask staff"))
        press("Show the exchanger")
        until(lambda: shows("Not safe to run: the sample exchanger stopped. Ask staff."))
        assert not shows("Recover: bring the arm home")  # staff only

        # Loading by hand: the question, and a reminder that stays until it is answered.
        seen.update(state="idle", slot=0, gripper=0, control=False, safe=True)
        until(lambda: not shows("The sample exchanger stopped while"))
        press("Samples")
        press("▸ Bar 1")
        press("This is on the stage…")
        until(asked)
        firefox("AcceptAlert", {})
        until(lambda: shows("Were the SmarActs homed after loading?"))
        press("Not yet")
        until(lambda: shows("The SmarActs were not homed after a bar was loaded by hand"))
        assert book.read()["homing"]["pending"]
        press("Camera")
        until(lambda: shows("The SmarActs were not homed after a bar was loaded by hand"))
        press("Yes, they were homed")
        until(lambda: not shows("were not homed after a bar was loaded by hand"))
        assert not book.read()["homing"]["pending"]
