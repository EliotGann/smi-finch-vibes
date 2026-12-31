"""From a spreadsheet to samples placed on the camera image, in Firefox over simulated services."""

import base64
import os
from pathlib import Path
import secrets
import socket
import threading
import time
from types import SimpleNamespace

from PIL import ImageDraw
import pytest
import uvicorn

from beamline_server import application
from examples import fixture_app
from acquire.tests.memory_redis import MemoryRedis
from acquire.samples import SampleBook
from test_browser import firefox, until  # noqa: F401 - pytest fixture
from test_windows import Beamline, picture

SHEET = "Sample\tBar\tNotes\tProposal\tThickness (nm)\tSolvent\n" + "".join(
    f"Film {i}\t{'Bar 1' if i < 4 else ''}\tspin coated\t{ {119: 111111, 120: 999001}.get(i, 123)}\t{20 + i}\tCB\n" for i in range(1, 121))
WHERE = {"Film 1": (300, 300), "Film 2": (420, 330), "Film 3": (560, 310)}


def test_import_assign_and_place(monkeypatch, tmp_path, firefox):  # noqa: F811
    monkeypatch.setenv("SMI_BROWSER_CACHE_DIR", str(tmp_path / "data"))
    app, _ = fixture_app(monkeypatch, secrets.token_hex(16), application)
    beamline = Beamline(monkeypatch)
    beamline.service.bookmarks = SampleBook(MemoryRedis())
    app.state.acquisition = beamline.service
    start = dict(beamline.pose)

    async def check(sessions, fresh=False):
        return {s: dict(ok=False, exists=s != "pass-999001", title="",
                        reason="does not exist" if s == "pass-999001" else "is not open to the present login, someone") for s in sessions}
    beamline.service.access = SimpleNamespace(check=check)

    def image():
        """Films that move with the piezo, as the real ones do."""
        dx, dy = beamline.pose["piezo_x"] - start["piezo_x"], beamline.pose["piezo_y"] - start["piezo_y"]
        found = picture(1, "#d9c27a")
        for x, y in WHERE.values():
            ImageDraw.Draw(found).ellipse((x + dx - 14, y + dy - 14, x + dx + 14, y + dy + 14), fill="#5a7bb0")
        return found
    beamline.image = image
    beamline.preview = lambda stack, x, y, w, h: dict(stack=stack, x=x, y=y, center=[480, 400], chi=0., dx=480 - x, dy=400 - y, units="um")

    def js(code, *args):
        return firefox("ExecuteScript", dict(script=code, args=args, newSandbox=True, sandbox="default"))["value"]

    def press(text, dialog=None):
        find = """const b=[...document.querySelectorAll('button')].find(b => !b.disabled && b.offsetParent &&
            (b.textContent.trim() === arguments[0] || b.getAttribute('aria-label') === arguments[0]));"""
        until(lambda: js(find + "return !!b", text))
        js(find + "setTimeout(() => b.click())", text)
        if dialog:
            until(lambda: alert(dialog))
            firefox("AcceptAlert", {})

    def alert(text):
        try:
            return text in firefox("GetAlertText", {})["value"]
        except AssertionError:
            return False

    def choose(label, option):
        js("""const s=document.querySelector(`[aria-label="${arguments[0]}"]`);
            const o=[...s.options].find(o => o.textContent.startsWith(arguments[1]));
            setTimeout(() => { s.value=o.value; s.dispatchEvent(new Event('change',{bubbles:true})); });""", label, option)

    def shows(text):
        return js("return document.body.innerText.includes(arguments[0])", text)

    def type_keys(text):
        firefox("PerformActions", {"actions": [{"type": "key", "id": "keys", "actions": [
            {"type": kind, "value": c} for c in text for kind in ("keyDown", "keyUp")]}]})

    def ctrl(*letters):
        firefox("PerformActions", {"actions": [{"type": "key", "id": "keys", "actions": [
            {"type": "keyDown", "value": "\ue009"}, *({"type": kind, "value": c} for c in letters for kind in ("keyDown", "keyUp")),
            {"type": "keyUp", "value": "\ue009"}]}]})

    def click(x, y, shift=True):
        """A real mouse click on an image pixel, with Shift held or not."""
        px, py = js("""const r=document.querySelector('.microscope .camera').getBoundingClientRect();
            return [Math.round(r.left + arguments[0] * r.width / 960), Math.round(r.top + arguments[1] * r.height / 720)]""", x, y)
        mouse = [{"type": "pointerMove", "origin": "viewport", "x": px, "y": py}, {"type": "pointerDown", "button": 0}, {"type": "pointerUp", "button": 0}]
        keys = [{"type": "pause"}] * 3
        if shift:
            mouse, keys = [{"type": "pause"}, *mouse, {"type": "pause"}], [{"type": "keyDown", "value": "\ue008"}, *keys, {"type": "keyUp", "value": "\ue008"}]
        firefox("PerformActions", {"actions": [
            {"type": "pointer", "id": "mouse", "parameters": {"pointerType": "mouse"}, "actions": mouse}, {"type": "key", "id": "keys", "actions": keys}]})

    def marks():
        """Where each named mark is drawn, in image pixels."""
        return js("""const found={};
            document.querySelectorAll('.microscope .sample-mark').forEach(g => {
                const t=g.querySelector('text'); if (!t) return;
                found[t.textContent.split(' · ')[0]]=g.getAttribute('transform').match(/-?[\\d.]+/g).map(Number); });
            return found""")

    def shot(name):
        if folder := os.environ.get("FINCH_SCREENSHOTS"):
            time.sleep(0.4)
            Path(folder, name + ".png").write_bytes(base64.b64decode(firefox("TakeScreenshot", {"full": False})["value"]))

    def record(name):
        return next(s for s in beamline.service.bookmarks.catalogue["samples"] if s["name"] == name)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        worker.start()
        try:
            until(lambda: server.started)
            firefox("SetWindowRect", dict(width=1920, height=1200))
            firefox("Navigate", {"url": f"http://127.0.0.1:{sock.getsockname()[1]}/browser?window=control"})
            until(lambda: shows("Cameras and sample position"))

            # Paste a list, check it, import it.
            press("Samples")
            until(lambda: shows("No samples for pass-123 yet"))
            press("Import a spreadsheet…")
            js("""const t=document.createElement('textarea'); t.id='sheet'; t.value=arguments[0]; document.body.append(t); t.focus();""", SHEET)
            ctrl("a", "c")
            js("document.getElementById('sheet').remove(); document.querySelector('[aria-label=\"Paste cells\"]').focus()")
            ctrl("v")
            until(lambda: shows("Answer the 2 yellow columns"))  # Bar is known by its name
            shot("samples-columns")
            for _ in range(2):
                left = js("return document.querySelectorAll('.preview th.likely').length")
                press("Yes")
                until(lambda: js("return document.querySelectorAll('.preview th.likely').length") == left - 1)
            assert js("return document.querySelectorAll('.preview th.known').length") == 4
            until(lambda: shows("120 new samples") and shows("Creates 1 holder: Bar 1"))
            shot("samples-import")
            assert js("return [...document.querySelectorAll('button')].find(b => b.textContent === 'Import 120 samples').disabled")
            js("document.querySelector('.proposal-check .missing input').click()")
            until(lambda: shows("119 new samples"))
            press("Import 119 samples")
            until(lambda: shows("Imported: 119 new samples"))
            until(lambda: js("return document.querySelector('[aria-label=\"Show samples\"]').textContent.includes('Not on a holder (116)')"))

            # A second holder takes a range of rows.
            js("""const i=document.querySelector('[aria-label="Name of a new holder"]');
                Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(i,'Bar 2');
                i.dispatchEvent(new Event('input',{bubbles:true}));""")
            press("Add holder")
            until(lambda: js("return document.querySelectorAll('.holder-card').length") == 2)
            choose("Show samples", "Not on a holder")
            until(lambda: js("return document.querySelector('.samples-page .sample-table tbody tr td b')?.textContent") == "Film 4")
            js("""const rows=document.querySelectorAll('.samples-page .sample-table tbody tr'); rows[0].click();
                setTimeout(() => rows[9].dispatchEvent(new MouseEvent('click', {bubbles: true, shiftKey: true})), 100);""")
            until(lambda: shows("10 chosen"))
            shot("samples-page")
            js("[...document.querySelectorAll('.holder-card')].find(c => c.textContent.includes('Bar 2')).querySelector('.put').click()")
            until(lambda: shows("10 samples put on Bar 2") and shows("0 of 10 placed"))

            # On the camera page, say which holder is on the stage; its samples come up one by one.
            press("Camera")
            until(lambda: js("return document.querySelector('.microscope .camera')?.naturalWidth === 960"))
            js("document.querySelector('[aria-controls=bookmark-panel]').click()")
            choose("Bar or holder on the stage", "Bar 1")
            until(lambda: alert("Is Bar 1 on the stage now?"))
            firefox("AcceptAlert", {})
            press("Yes, homed")  # loaded by hand: were the SmarActs homed?
            until(lambda: not shows("Were the SmarActs homed after loading?"))
            until(lambda: shows("Shift+click places Film 1"))
            click(*WHERE["Film 1"])
            until(lambda: shows("Shift+click places Film 2"))
            press("Add or place samples")
            until(lambda: shows("Click Film 2"))
            press("Skip ▶")
            until(lambda: shows("Click Film 3"))
            press("◀ Back")
            until(lambda: shows("Click Film 2"))
            press("Move to a spot")
            click(*WHERE["Film 2"])
            until(lambda: shows("Shift+click places Film 3"))
            shot("camera-placing")
            click(*WHERE["Film 3"])
            until(lambda: shows("Shift+click saves a sample there") and len(marks()) == 3)
            for name, where in WHERE.items():
                assert marks()[name] == pytest.approx(where, abs=1.5)
            assert record("Film 1")["nominal"]["piezo_x"] == pytest.approx(1200 + 180, abs=1.5)
            assert not beamline.sent  # saving moves nothing

            # Marks stay on their samples when the piezo or the Huber moves.
            beamline.pose.update(piezo_x=start["piezo_x"] + 60, piezo_y=start["piezo_y"] - 40)
            until(lambda: marks()["Film 1"] == pytest.approx([360, 260], abs=1.5))
            shot("camera-moved")
            beamline.pose["stage_x"] += 0.03
            until(lambda: marks()["Film 1"] == pytest.approx([390, 260], abs=1.5))
            beamline.pose["stage_x"] -= 0.03
            until(lambda: marks()["Film 1"] == pytest.approx([360, 260], abs=1.5))

            # Shift+click, type, Tab, details. The next Shift+click saves the first one by itself.
            click(700, 200)
            until(lambda: js("return document.activeElement?.getAttribute('aria-label') === 'New sample name'"))
            type_keys("Extra 1\ue004by hand")
            until(lambda: js("return document.querySelector('[aria-label=\"New sample details\"]').value") == "by hand")
            shot("camera-add")
            click(200, 240)
            until(lambda: "Extra 1" in marks())
            assert marks()["Extra 1"] == pytest.approx([700, 200], abs=1.5) and record("Extra 1")["md"]["notes"] == "by hand"
            assert js("return document.querySelector('[aria-label=\"New sample name\"]').value") == ""
            type_keys("Extra 1\ue007")
            until(lambda: shows("There is already a sample named"))
            type_keys("b\ue007")
            until(lambda: "Extra 1b" in marks() and not js("return !!document.querySelector('.add-sample')"))

            # A normal click still previews a move, and saves nothing.
            count = len(beamline.service.bookmarks.catalogue["samples"])
            click(500, 420, shift=False)
            until(lambda: js("return !!document.querySelector('.microscope .move-mark')"))
            assert len(beamline.service.bookmarks.catalogue["samples"]) == count
            assert js("return document.documentElement.scrollWidth <= innerWidth + 1")
            assert js("""return ['.microscope .zoom-view', '.move-bar'].every(q =>
                document.querySelector(q).getBoundingClientRect().bottom <= innerHeight)""")
        except BaseException:
            print(js("return document.body.innerText")[:3000])
            shot("failure")
            raise
        finally:
            server.should_exit = True
            worker.join(12)
