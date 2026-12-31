"""From a list of 30 films without a bar to bars in the exchanger's places, in Firefox over simulated services."""

import secrets
import socket
import threading

import pytest
import uvicorn

from acquire import service as acquire_service
from acquire.samples import SampleBook
from acquire.tests.memory_redis import MemoryRedis
from beamline_server import application
from examples import fixture_app
from test_browser import firefox, until  # noqa: F401 - pytest fixture
from test_windows import Beamline

SHEET = "Sample\tThickness (nm)\n" + "".join(f"Film {i:02d}\t{20 + i}\n" for i in range(1, 31))
LIMITS = {"piezo_x": (-65000.0, 5000.0), "piezo_y": (-5000.0, 5000.0), "piezo_z": (0.0, 10000.0), "stage_x": (-50.0, 50.0), "stage_y": (-50.0, 50.0), "stage_z": (-25.0, 25.0)}


def test_thirty_films_over_bars_then_one_turned_and_one_fallen(monkeypatch, tmp_path, firefox):  # noqa: F811
    monkeypatch.setenv("SMI_BROWSER_CACHE_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(acquire_service, "read_limits", lambda camera: LIMITS)
    app, _ = fixture_app(monkeypatch, secrets.token_hex(16), application)
    beamline = Beamline(monkeypatch)
    book = beamline.service.bookmarks = SampleBook(MemoryRedis())
    app.state.acquisition = beamline.service
    stage = beamline.pose.get("stage_x", 0.0)

    def js(code, *args):
        return firefox("ExecuteScript", dict(script=code, args=args, newSandbox=True, sandbox="default"))["value"]

    def press(text, dialog=None):
        find = """const b=[...document.querySelectorAll('button')].find(b => !b.disabled && b.offsetParent &&
            (b.textContent.trim() === arguments[0] || b.getAttribute('aria-label') === arguments[0]));"""
        until(lambda: js(find + "return !!b", text))
        js(find + "setTimeout(() => b.click())", text)
        if dialog:
            until(lambda: dialog in firefox("GetAlertText", {})["value"] if alert() else False)
            firefox("AcceptAlert", {})

    def alert():
        try:
            firefox("GetAlertText", {})
            return True
        except AssertionError:
            return False

    def shows(text):
        return js("return document.body.innerText.includes(arguments[0])", text)

    def choose(label, option):
        js("""const s=document.querySelector(`[aria-label="${arguments[0]}"]`);
            const o=[...s.options].find(o => o.textContent.startsWith(arguments[1]));
            setTimeout(() => { s.value=o.value; s.dispatchEvent(new Event('change',{bubbles:true})); });""", label, option)

    def ctrl(*letters):
        firefox("PerformActions", {"actions": [{"type": "key", "id": "keys", "actions": [
            {"type": "keyDown", "value": "\ue009"}, *({"type": kind, "value": c} for c in letters for kind in ("keyDown", "keyUp")),
            {"type": "keyUp", "value": "\ue009"}]}]})

    def samples():
        return {s["name"]: s for s in book.read(fresh=True)["samples"]}

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        worker.start()
        try:
            until(lambda: server.started)
            firefox("SetWindowRect", dict(width=1440, height=900))
            firefox("Navigate", {"url": f"http://127.0.0.1:{sock.getsockname()[1]}/browser?window=control"})
            until(lambda: shows("Cameras and sample position"))

            press("Samples")
            press("Import a spreadsheet…")
            js("""const t=document.createElement('textarea'); t.id='sheet'; t.value=arguments[0]; document.body.append(t); t.focus();""", SHEET)
            ctrl("a", "c")
            js("document.getElementById('sheet').remove(); document.querySelector('[aria-label=\"Paste cells\"]').focus()")
            ctrl("v")
            until(lambda: shows("Answer the yellow column"))
            press("Yes")
            until(lambda: shows("No bar named: they are imported without a bar"))
            assert not js("return !!document.querySelector('.import-bar [role=alert]')")  # a note, not an error
            press("Import 30 samples")

            # The panel opens by itself and says what fits before anything is done.
            until(lambda: shows("Spread 30 samples over bars"))
            until(lambda: shows("fit on one bar") and shows("30 samples need 3 bars"))
            assert not any(s["holder_id"] for s in samples().values())
            choose("Where the first sample is", "where the stage is now")
            until(lambda: shows(f"X = {stage:g} mm"))
            make = js("return [...document.querySelectorAll('.spread-bars .primary')].map(b => b.textContent).find(t => t.startsWith('Make'))")
            press(make)
            until(lambda: shows("Bars made") and all(s["holder_id"] for s in samples().values()))
            found = samples()
            assert found["Film 01"]["md"]["to_confirm"] and found["Film 01"]["md"]["columns"]["Slot on bar"] == 1
            first, second = found["Film 01"]["nominal"]["stage_x"], found["Film 02"]["nominal"]["stage_x"]
            assert first == pytest.approx(stage) and second == pytest.approx(first - 10)  # the bar runs the longer way, 10 mm from one to the next
            mine = sorted((s for s in found.values() if s["holder_id"] == found["Film 01"]["holder_id"]), key=lambda s: s["md"]["columns"]["Slot on bar"])
            end = mine[-1]["nominal"]["stage_x"]

            # One bar the other way round: names stay, positions change ends. One film fell off: its slot stays.
            js("[...document.querySelectorAll('.holder-card .scan')].find(b => b.textContent.includes('Bar 1')).click()")
            press("This bar is the other way round…", "other way round")
            until(lambda: samples()["Film 01"]["nominal"]["stage_x"] != first)
            now = samples()
            assert now["Film 01"]["nominal"]["stage_x"] == pytest.approx(end) and now[mine[-1]["name"]]["nominal"]["stage_x"] == pytest.approx(first)
            press("Film 02 fell off")
            until(lambda: samples()["Film 02"]["md"].get("gone"))
            assert samples()["Film 03"]["md"]["columns"]["Slot on bar"] == 3  # nothing was renumbered
        except BaseException:
            print(js("return document.body.innerText")[:3000])
            raise
        finally:
            server.should_exit = True
            worker.join(12)
