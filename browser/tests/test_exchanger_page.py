"""The sample exchanger in a real Firefox: the banner on every Control page while it moves, the page, and the question after a bar is loaded by hand."""

import secrets
import socket
import threading
import time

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
        until(lambda: shows("The exchanger is out of the way. Bar 2 is on the stage."))
        assert book.read()["mounted"] == ids[1]

        # A fault: what happened, where the bar is, and who to ask.
        seen.update(state="fault", step="", progress=60, slot=None, gripper=1, control=True, safe=False, result=dict(count="2", ok=False, reason="grip lost"))
        until(lambda: shows("The sample exchanger stopped while") and shows("What happened") and shows("Grip lost.") and shows("Ask beamline staff"))
        assert shows("Where the bar is") and shows("Vacuum, detectors, shutter") and shows("The queue")  # in this order
        press("Show the exchanger")
        until(lambda: shows("Not safe to run: the sample exchanger stopped. Ask staff."))
        assert not shows("Recover: bring the arm home")  # staff only
        assert shows("Hold the exchanger") is False  # nothing moves, so nothing to hold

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


def test_the_banner_offers_hold_and_the_night_goes_on_after_a_recovery(monkeypatch, tmp_path, firefox):  # noqa: F811
    monkeypatch.setenv("SMI_BROWSER_CACHE_DIR", str(tmp_path / "data"))
    app, _ = fixture_app(monkeypatch, secrets.token_hex(16), application)
    beamline = Beamline(monkeypatch)
    beamline.service.bookmarks = book = SampleBook(MemoryRedis())
    app.state.acquisition = beamline.service
    beamline.allowed["plans/allowed"]["plans_allowed"].update({p: {"name": p} for p in ("exchange_holder", "return_holder")})
    beamline.service.exchange_notes_book = notes = exchanger.Notes(MemoryRedis())
    ids = [book.edit(dict(op="holder", name=f"Bar {n}"))["holder_id"] for n in (1, 2)]
    for n, hid in enumerate(ids, 1):
        book.edit(dict(op="bar_place", holder_id=hid, place=n))
        book.edit(dict(op="add", name=f"Film {n}", holder_id=hid), "pass-123")
    book.edit(dict(op="mount", holder_id=ids[1], previous=None))
    seen = dict(state="idle", step="", progress=None, slot=2, gripper=0, slots={n: "full" if n < 3 else "empty" for n in range(1, 9)}, safe=True, ready=True,
                why_not="", control=False, homed=True, result=None)
    monkeypatch.setattr(exchanger, "read", lambda: dict(seen))
    notes.edit(lambda n: n.update(stage=dict(by="Ann", at=1.0)))

    def js(code, *args):
        return firefox("ExecuteScript", dict(script=code, args=args, newSandbox=True, sandbox="default"))["value"]

    def shows(text):
        return js("return document.body.innerText.includes(arguments[0])", text)

    def press(text):
        find = "const b=[...document.querySelectorAll('button')].find(b => b.textContent.trim() === arguments[0] && b.offsetParent);"
        until(lambda: js(find + "return !!b", text))
        js(find + "setTimeout(() => b.click())", text)

    def fresh():
        beamline.service.exchange_time = -float("inf")

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        home = f"http://127.0.0.1:{sock.getsockname()[1]}/browser"
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True).start()
        until(lambda: server.started)
        firefox("SetWindowRect", dict(width=1440, height=900))
        firefox("Navigate", {"url": f"{home}?window=control"})
        until(lambda: js("return [...document.querySelectorAll('.page-rail button')].some(b => b.textContent === 'Sample exchanger')"))
        press("Sample exchanger")
        until(lambda: shows("The exchanger is out of the way. Bar 2 is on the stage."))

        # What was measured beats what somebody said: the list is made to agree, and both are said on the pages that matter.
        book.edit(dict(op="mount", holder_id=ids[0], previous=ids[1]))
        until(lambda: book.read()["mounted"] == ids[1])
        press("Samples")
        until(lambda: shows("It was said that Bar 1 is on the stage, but the exchanger measured Bar 2 (place 2)"))
        until(lambda: shows("Is this Bar 2?") and shows("Bar 2 has 1 film, the first one is Film 2"))  # Finch cannot see which bar is in a place: compare it
        assert js("return !!document.querySelector('.bar-check select[aria-label=\"Another bar\"]')")

        # Moving: the banner has the buttons for the arm, and says that the queue's Pause is not one of them.
        seen.update(state="loading", step="Pickup the Sample", progress=20, control=True, safe=False)
        until(lambda: shows("The sample exchanger is changing the bar: Bar 2 goes back"))
        assert shows("Hold the exchanger") and shows("Stop the exchanger…") and shows("do not act on the arm")
        seen["state"] = "held"
        until(lambda: shows("Resume the exchanger") and shows("The arm is parked half way"))
        assert not js("return !!document.querySelector('.exchange-banner.loud')")  # louder only after some minutes

        # A fault with the gripper unknown, then the recovery: never green, and the night can go on only when it is known.
        seen.update(state="fault", slot=0, gripper=None, progress=40, result=dict(count="2", ok=False, reason="grip lost"))
        notes.edit(lambda n: n.update(interrupted=dict(to=ids[0], back=None, at=1.0, reason="grip lost")))
        until(lambda: shows("Nobody knows whether the gripper holds a bar"))
        seen.update(state="idle", control=False, safe=True, progress=None)
        until(lambda: shows("The exchange to Bar 1 was cut off") and shows("nobody knows whether the gripper holds a bar"))
        assert shows("Load Bar 1 (about 3 minutes)") and shows("Leave Bar 1 out tonight")  # what it will do, and the way out for a bar that is gone
        assert js("return [...document.querySelectorAll('.exchange-banner button')].find(b => b.textContent.startsWith('Load Bar 1 again')).disabled")
        assert not js("return document.body.innerText.includes('is out of the way')")  # not while the gripper is unknown
        seen["gripper"] = 0
        until(lambda: not js("return [...document.querySelectorAll('.exchange-banner button')].find(b => b.textContent.startsWith('Load Bar 1 again'))?.disabled ?? true"))
        assert shows("The exchanger is ready, but no bar is on the stage. Load one.")  # right, but not "safe to run"

        # The page: a place that looks empty cannot be loaded, the shutter is closed with the load, and the confirmation says why it waits.
        seen["slots"][1] = "empty"
        press("Sample exchanger")
        until(lambda: shows("Place 1 looks empty, but nobody has asked the sensors since the exchanger started") and shows("Press Look again (it moves nothing)"))
        assert js("return [...document.querySelectorAll('.exchange-place')][0].querySelector('button.primary').disabled")
        seen["slots"][1] = "full"
        beamline.shutter = "open"
        until(lambda: shows("Close the shutter and load"))
        beamline.shutter = "closed"
        beamline.chamber = "vented"
        notes.edit(lambda n: n.pop("stage", None))
        until(lambda: shows("Not while the chamber is vented"))
        assert shows("I do not know") and shows("Look again at the places")  # for everybody: it moves nothing
        assert js("return [...document.querySelectorAll('button')].find(b => b.textContent === 'Yes, that is so').disabled")

        # Every state is drawn whole, whatever the exchanger and the notes say.
        beamline.chamber = "pumped"
        for state, slot, gripper in (("aborted", None, None), ("fault", 3, 1), ("held", 0, 2), ("idle", None, 0), ("idle", 5, 0), ("idle", 1, None), ("stowed", 2, 2)):
            seen.update(state=state, slot=slot, gripper=gripper)
            fresh()
            until(lambda: shows("Place 8"))
            time.sleep(1.2)
            assert not shows("This page has a problem"), (state, slot, gripper)
            assert shows("Place 1") and js("return document.querySelectorAll('.exchange-place').length") == 8


def test_a_crash_of_the_exchanger_page_or_of_the_banner_never_hides_hold_and_stop(monkeypatch, tmp_path, firefox):  # noqa: F811
    monkeypatch.setenv("SMI_BROWSER_CACHE_DIR", str(tmp_path / "data"))
    app, _ = fixture_app(monkeypatch, secrets.token_hex(16), application)
    beamline = Beamline(monkeypatch)
    beamline.service.bookmarks = book = SampleBook(MemoryRedis())
    app.state.acquisition = beamline.service
    beamline.service.exchange_notes_book = exchanger.Notes(MemoryRedis())
    for n in (1, 2):
        book.edit(dict(op="bar_place", holder_id=book.edit(dict(op="holder", name=f"Bar {n}"))["holder_id"], place=n))
    seen = dict(state="loading", step="Pickup the Sample", progress=30, slot=0, gripper=1, slots={n: "full" for n in range(1, 9)}, safe=False, ready=True, why_not="", control=True,
                homed=True, result=None)
    monkeypatch.setattr(exchanger, "read", lambda: dict(seen))
    crash = dict(page=False, banner=False)
    real_state, real_view = exchanger.state, exchanger.view

    async def state(acq):
        out = await real_state(acq)
        return dict(out, places=[None] * 8) if crash["page"] else out

    def view(*args, **kwargs):
        out = real_view(*args, **kwargs)
        if crash["banner"] and out.get("exchange"):
            out["exchange"]["report"] = [None]  # a line that cannot be drawn
            out["exchange"]["stopped"] = True
        return out
    monkeypatch.setattr(exchanger, "state", state)
    monkeypatch.setattr(exchanger, "view", view)

    def js(code, *args):
        return firefox("ExecuteScript", dict(script=code, args=args, newSandbox=True, sandbox="default"))["value"]

    def shows(text):
        return js("return document.body.innerText.includes(arguments[0])", text)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        home = f"http://127.0.0.1:{sock.getsockname()[1]}/browser"
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True).start()
        until(lambda: server.started)
        firefox("SetWindowRect", dict(width=1440, height=900))
        firefox("Navigate", {"url": f"{home}?window=control"})
        until(lambda: shows("Hold the exchanger") and shows("Stop the exchanger…"))
        crash["page"] = True
        js("[...document.querySelectorAll('.page-rail button')].find(b => b.textContent === 'Sample exchanger').click()")
        until(lambda: shows("This page has a problem"))
        assert shows("Hold the exchanger") and shows("Stop the exchanger…")  # the banner does not depend on the page
        crash["page"], crash["banner"] = False, True
        beamline.service.exchange_time = -float("inf")
        until(lambda: shows("The sample exchanger banner has a problem"))
        assert shows("Hold the exchanger") and shows("Stop the exchanger…") and shows("Resume the exchanger")  # a plain row, whatever broke
