"""The Beam setup page in a real Firefox: it is for staff only, a click on a detector picture only proposes, and the steps send the plans of the contract."""

import json
import secrets
import socket
import threading
import zlib

import numpy as np
import uvicorn

from acquire import service as acquire_service
from acquire.beam_setup import PUBLISHED, Places
from acquire.tests.memory_redis import MemoryRedis
from beamline_server import application
from examples import fixture_app
from test_browser import firefox, until  # noqa: F401 - pytest fixture
from test_windows import Beamline

PLANS = ("setup_energy", "setup_shot", "setup_direct_beam", "setup_move", "setup_back", "feedback_on", "feedback_off")


class Store:
    """What the worker publishes, and a few of the readings the other pages ask for."""

    def __init__(self, old):
        self.old, self.data = old, {}

    def raw(self, db, *keys):
        return [self.data.get(k) for k in keys]

    def ask(self, db, *keys):
        return [json.loads(v) if v is not None else None for v in self.raw(db, *keys)]

    def read(self, db, *keys):
        return [self.ask(db, k)[0] if k.startswith("swaxsstatus:setup") else self.old(db, k)[0] for k in keys]


def test_beam_setup_page(monkeypatch, tmp_path, firefox):  # noqa: F811
    monkeypatch.setenv("SMI_BROWSER_CACHE_DIR", str(tmp_path / "data"))
    app, _ = fixture_app(monkeypatch, secrets.token_hex(16), application)
    beamline = Beamline(monkeypatch)
    app.state.acquisition = beamline.service
    beamline.allowed["plans/allowed"]["plans_allowed"].update({p: {"name": p} for p in PLANS})
    beamline.service.place_book = Places(MemoryRedis())
    store = beamline.service.store = Store(beamline.service.store.read)
    image = np.full((60, 80), 2, "<i4")
    image[30, 40], image[:, 10] = 5000, -1
    store.data[f"{PUBLISHED}:image:saxs"] = zlib.compress(image.tobytes())
    store.data[f"{PUBLISHED}:image:saxs:info"] = json.dumps(dict(shape=[60, 80], dtype="int32", uid="u1", at=1.0))
    store.data[PUBLISHED] = json.dumps(dict(
        beamstop=dict(kind="rod", state="rod", x=4.5, y=0, saved_x=3.2), waxs_beamstop=dict(x=11.2, y=0, expected_x=8.0, arc=0.0),
        centre=dict(saxs=[41.0, 29.0]), last=dict(saxs=dict(uid="u1", scan_id=9, at=1.0, exposure=1.0, attenuation=1e6, peak_rate=1.5e5, peak=[40, 30],
                                                           centroid=None, label="blank", direct=False, energy=16100.0, arc=0.0, stop_x=4.5)),
        scan=None, saved=[dict(what="beamstop", at=10.0, z=5000.0, by="staff", undone=False)], problem=""))
    z, plain = [5000.5], beamline.beamline
    monkeypatch.setattr(acquire_service, "beamline_status", lambda store: dict(plain(store), saxs_z=z[0], saxs_moving=False))

    def js(code, *args):
        return firefox("ExecuteScript", dict(script=code, args=args, newSandbox=True, sandbox="default"))["value"]

    def press(text, dialog=False):
        find = "const b=[...document.querySelectorAll('button,summary')].find(b => b.textContent.trim().startsWith(arguments[0]) && !b.disabled && b.offsetParent);"
        until(lambda: js(find + "return !!b", text))
        js(find + "setTimeout(() => b.click())", text)
        if dialog:
            until(asked)
            firefox("AcceptAlert", {})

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
        firefox("SetWindowRect", dict(width=1440, height=1000))
        firefox("Navigate", {"url": f"{home}?window=control"})
        until(lambda: shows("Cameras and sample position"))
        assert "Beam setup" not in rail() and not shows("since the beamstop was last set")
        z[0] = 5003.2  # a long move of the 2M: everybody is told, without staff tools
        until(lambda: shows("moved from 5000.0 mm to 5003.2 mm since the beamstop was last set"))
        assert not js("return [...document.querySelectorAll('.beamstop-reminder button')].length")
        press("Staff tools", dialog=True)
        press("It is fine here", dialog=True)
        until(lambda: not shows("since the beamstop was last set"))
        z[0] = 5004.5  # staff said it is fine at 5003.2: 1.3 mm further is a new reminder
        until(lambda: shows("moved from 5003.2 mm to 5004.5 mm"))
        z[0] = 5003.4
        until(lambda: not shows("since the beamstop was last set"))
        until(lambda: "Beam setup" in rail())
        press("Beam setup")
        until(lambda: shows("Interlocks and front end shutter"))
        js("document.querySelectorAll('details.setup-step').forEach(d => d.open = true)")
        until(lambda: shows("The worker does not offer setup_scan_beamstop yet"))  # greyed, with the reason, not hidden

        sent = len(beamline.sent)
        press("SAXS picture")
        until(lambda: len(beamline.sent) > sent)
        assert (beamline.sent[-1]["name"], beamline.sent[-1]["args"]) == ("setup_shot", ["saxs", 1.0])
        press("Save a beam position snapshot")
        until(lambda: beamline.posted and beamline.posted[-1] == "snapshot_save")
        assert shows("Beam setup,") or js("return document.querySelector('.setup-olog').value").startswith("Beam setup,")

        js("document.querySelectorAll('[role=tab]')[1].click()")
        until(lambda: js("return !!document.querySelector('.detector-plot .heatmaplayer')"))
        until(lambda: shows("largest count 5000 at (40, 30)"))
        assert shows("saved direct beam (41, 29)")
        sent, calls = len(beamline.sent), len(beamline.posted)
        x, y = js("""const r = document.querySelector('.detector-plot .nsewdrag').getBoundingClientRect();
            return [Math.round(r.left + r.width / 2), Math.round(r.top + r.height / 2)];""")
        firefox("PerformActions", {"actions": [{"type": "pointer", "id": "mouse", "parameters": {"pointerType": "mouse"}, "actions": [
            {"type": "pointerMove", "origin": "viewport", "x": x, "y": y}, {"type": "pointerDown", "button": 0}, {"type": "pointerUp", "button": 0}]}]})
        until(lambda: shows("Accept as the direct beam"))
        assert (len(beamline.sent), len(beamline.posted)) == (sent, calls)  # a click proposes; nothing moves or is saved
        press("Accept as the direct beam")
        until(lambda: beamline.posted[-1] == "setup_save_center")

        press("Back to measuring")
        until(lambda: beamline.sent[-1]["name"] == "setup_back")
        press("Hide staff tools", dialog=False)
        until(lambda: "Beam setup" not in rail())
