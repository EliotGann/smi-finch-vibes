"""The Beam setup page in a real Firefox: it is for staff only, a click on a detector picture only proposes, and the steps send the plans of the contract."""

import json
import time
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

PLANS = ("setup_energy", "setup_shot", "setup_direct_beam", "setup_move", "setup_back", "feedback_on", "feedback_off", "move_huber_xy")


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
        beam=False, scan=None, saved=[dict(what="beamstop", at=10.0, z=5000.0, by="staff", undone=False)], problem=""))
    z, plain = [5000.5], beamline.beamline
    monkeypatch.setattr(acquire_service, "beamline_status", lambda store: dict(plain(store), saxs_z=z[0], saxs_moving=False))

    def js(code, *args):
        return firefox("ExecuteScript", dict(script=code, args=args, newSandbox=True, sandbox="default"))["value"]

    def press(text, dialog=False):
        find = "const b=[...document.querySelectorAll('button,summary')].find(b => b.textContent.trim().startsWith(arguments[0]) && !b.disabled && b.offsetParent && (b.tagName === 'SUMMARY' || !b.closest('details:not([open])')));"
        until(lambda: js(find + "return !!b", text))
        js(find + "setTimeout(() => b.click())", text)
        if dialog:
            until(asked)
            firefox("AcceptAlert", {})

    def open_step(title):
        js("[...document.querySelectorAll('summary .title')].find(t => t.textContent.startsWith(arguments[0])).click()", title)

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

        # The checklist: a chevron on what opens, none on the lines of Phoebus, one current step, Next ticks and moves on.
        assert js("return [document.querySelectorAll('.setup-step.phoebus .chevron').length, document.querySelectorAll('details.setup-step > summary .chevron').length]") == [0, 11]
        current = lambda: js("return [...document.querySelectorAll('.setup-step.current')].map(e => e.dataset.step)")
        opened = lambda: js("return [...document.querySelectorAll('details.setup-step[open]')].map(e => e.dataset.step)")
        assert current() == ["1"] and opened() == []  # everything is folded at first
        time.sleep(1)  # the page settles once below the bars
        place = js("return scrollY")
        for n in range(2, 7):  # one-line steps are current too; at most one step is open
            press("Next step")
            until(lambda: current() == [str(n)] and opened() == ([str(n)] if n in (3, 6) else []))
        until(lambda: js("return document.querySelectorAll('.setup-tick.done').length") == 5)
        for n, now in ((9, ["9"]), (11, ["11"]), (11, []), (3, ["3"])):  # a click opens a step and folds the others, a second one folds it
            js(f"document.querySelector('details.setup-step[data-step=\"{n}\"] > summary').click()")
            until(lambda: opened() == now and current() == [str(n)])
        time.sleep(0.3)
        assert js("return scrollY") == place  # only the list scrolls
        js("document.querySelector('.setup-tick[aria-label=\"Step 3 done\"]').click()")  # a tick can be taken away
        until(lambda: js("return document.querySelectorAll('.setup-tick.done').length") == 4)
        press("Start over")
        until(lambda: js("return document.querySelectorAll('.setup-tick.done').length") == 0 and shows("0 of 15 steps done"))

        # A step that needs a picture shows it: the camera for the YAG, SAXS for the pictures of SAXS.
        selected = lambda: js("return document.querySelector('[role=tab][aria-selected=true]').textContent")
        open_step("YAG screen into the camera centre")
        until(lambda: selected() == "On-axis camera" and current() == ["7"])
        top = lambda: js("const r = document.querySelector('.camera-setup .zoom-view')?.getBoundingClientRect(); return !r ? [0, 0, 0, 0] : [r.left, r.top, r.width, r.height]")
        until(lambda: top()[2] > 100)
        time.sleep(1)  # the page scrolls to the step, then it is still
        before = top()
        js("""const img = document.querySelector('.camera-setup img.camera'), r = img.getBoundingClientRect();
            setTimeout(() => img.dispatchEvent(new MouseEvent('click', {bubbles: true, detail: 1, clientX: r.left + r.width * 0.4, clientY: r.top + r.height * 0.4})));""")
        until(lambda: beamline.clicked and shows("Preview only: huber calibration must use mm"))  # the fixture only calibrates the fine stage: the answer is said above the picture
        assert top() == before  # and a text coming above it does not move the picture
        press("Cancel") if shows("Cancel") else None
        until(lambda: top() == before)
        open_step("Pictures of SAXS and WAXS")
        until(lambda: selected() == "SAXS" and current() == ["10"])
        open_step("Centre the SAXS beamstop")
        until(lambda: current() == ["11"])
        js("const d = document.querySelector('details.setup-step[data-step=\"10\"]'); if (!d.open) d.querySelector('summary').click()")

        until(lambda: shows("There is no beam now. With the photon shutter closed you can try everything; such pictures are not used for anything."))
        until(lambda: shows("Taken without beam: only a try-out."))  # the record has no `dark` key, which counts as dark
        assert not shows("would give a peak")  # and says nothing about the next step
        sent = len(beamline.sent)
        press("SAXS picture")
        until(lambda: len(beamline.sent) > sent)
        assert (beamline.sent[-1]["name"], beamline.sent[-1]["args"]) == ("setup_shot", ["saxs", 1.0])
        until(lambda: shows("The worker does not offer setup_scan_beamstop yet") or js("const d = document.querySelector('details.setup-step[data-step=\"11\"]'); if (!d.open) d.querySelector('summary').click(); return false"))
        open_step("Snapshot and Olog")
        press("Save a beam position snapshot")
        until(lambda: beamline.posted and beamline.posted[-1] == "snapshot_save")
        assert js("return document.querySelector('.setup-olog').value").startswith("Beam setup,")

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

        # An older worker publishes the stored lists as text: the step shows them, and a save that cannot be undone says so.
        published = json.loads(store.data[PUBLISHED])
        plain = json.dumps(published)
        published["md"] = dict(saxs=dict(beam_centre="[41.0, 29.0]", sdd=5000.0, bs="rod", bs_x=3.2), waxs=dict(beam_centre="unknown"))
        published["saved"].append(dict(what="center", det="saxs", at=11.0, undone=False, old_md="{'beam_centre': [1, 2]}"))
        store.data[PUBLISHED] = json.dumps(published)
        js("const d = document.querySelector('details.setup-step[data-step=\"12\"]'); if (!d.open) d.querySelector('summary').click()")
        until(lambda: shows("Stored now") and shows("(41, 29)"))
        assert not shows("This page has a problem")
        open_step("Centre the SAXS beamstop")
        until(lambda: shows("The last save cannot be undone"))
        store.data[PUBLISHED] = plain

        # The beamstop is out: Put the beamstop in keeps the attenuation, if the worker can; the top button is not "Back to measuring".
        published = json.loads(store.data[PUBLISHED])
        published.update(beam=True, beamstop=dict(kind="rod", state="rod_removed", x=4.5, y=0, saved_x=3.2), unreachable=["attenuator foil 1-2"])
        store.data[PUBLISHED] = json.dumps(published)
        until(lambda: shows("The queue server has no connection to: attenuator foil 1-2. Reload the worker (Queue page, staff)."))
        open_step("Pictures of SAXS and WAXS")
        until(lambda: shows("Put the beamstop in, attenuators out") and shows("it needs the new profile"))  # this worker has no keep_foils
        assert not shows("Back to measuring")
        beamline.allowed["plans/allowed"]["plans_allowed"]["setup_back"] = {"name": "setup_back", "parameters": [{"name": "keep_foils"}]}
        beamline.service.pictures.parameters = {}
        until(lambda: js("return [...document.querySelectorAll('.setup-back button')].map(b => b.textContent)") == ["Put the beamstop in"])
        sent = len(beamline.sent)
        press("Put the beamstop in")
        until(lambda: len(beamline.sent) > sent)
        assert (beamline.sent[-1]["name"], beamline.sent[-1]["kwargs"]) == ("setup_back", dict(keep_foils=True))
        published["beamstop"]["state"] = "rod"
        store.data[PUBLISHED] = json.dumps(published)
        until(lambda: js("return [...document.querySelectorAll('.setup-back button')].map(b => b.textContent)") == ["Finish: beamstop in, attenuators out"])
        assert shows("takes the attenuators out")  # what it does is said beside it
        beamline.sent[-1]["result"]["exit_status"] = "completed"
        press("Finish: beamstop in, attenuators out", dialog=True)
        until(lambda: beamline.sent[-1]["name"] == "setup_back" and beamline.sent[-1].get("kwargs") is None)
        press("Hide staff tools", dialog=False)
        until(lambda: "Beam setup" not in rail())
