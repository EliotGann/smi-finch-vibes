"""Control and Analysis as two Firefox windows over simulated services; nothing leaves the host."""

import base64
import json
import os
from pathlib import Path
import secrets
import socket
import threading
import time
from types import SimpleNamespace

import httpx
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter
import uvicorn

from acquire import overlays, readbacks
from acquire import service as acquire_service
from acquire.commissioning import Commissioning
from acquire.queue_controls import QueueControls
from acquire.samples import PREFIX, SampleBook
from acquire.service import Acquisition
from acquire.user_controls import UserControls
from acquire.workstation import QueueMonitor
from acquire.tests.memory_redis import MemoryRedis
from beamline_server import application
from examples import fixture_app
import qserver
from test_browser import firefox, until  # noqa: F401 - pytest fixture

POSE = dict(piezo_x=1200.0, piezo_y=-340.0, piezo_z=5000.0, piezo_th=0.0, piezo_chi=0.0,
            stage_x=0.5, stage_y=1.25, stage_z=0.0, stage_theta=0.1, stage_chi=0.0)


def picture(seed, colour):
    noise = np.random.default_rng(seed).integers(40, 90, (96, 128), np.uint8)
    image = Image.fromarray(noise).resize((960, 720)).filter(ImageFilter.GaussianBlur(6)).convert("RGB")
    ImageDraw.Draw(image).rectangle((180, 380, 800, 430), fill=colour)
    return image


class Beamline:
    """Queue, cameras, positions and samples behind the real HTTP routes."""

    def __init__(self, monkeypatch):
        self.clicked = []
        self.sent, self.posted, self.background, self.chamber = [], [], 0, "pumped"
        self.running = False
        names = [*(f"sample_piezo_{a}" for a in ("x", "y", "z", "th", "chi")),
                 *(f"stage_{a}" for a in ("x", "y", "z", "theta", "chi")),
                 "waxs", "energy", "attenuation", "oav_acquire_time", "oav2_acquire_time", "pil2M", "pil900KW"]
        plans = ("mv", "mvr", "count", "load_sample", "move_piezo_xy", "move_piezo_xz", "acquire_from_spec", "shopen", "shclose",
                 "start_pump", "start_vent", "linkam_set", "linkam_off", "camera_snapshot", "move_stages")
        self.allowed = {
            "plans/allowed": {"plans_allowed": {p: {"name": p} for p in plans}},
            "devices/allowed": {"devices_allowed": {n: {"is_movable": True} for n in names}},
        }
        monitor = QueueMonitor(self.get)
        monitor.controls = Commissioning(self.get, self.immediate, exposure="oav_acquire_time",
                                         piezo_jogs=True, huber_jogs=True)
        monitor.controls.chamber_active = self.chamber_active
        monitor.queue_controls = QueueControls(self.get, self.post, monitor.controls)
        self.service = Acquisition(monitor, dict(click_move_max_um=10000, bookmarks=True, bookmark_goto_max_um=10000))
        self.service.controls = UserControls(monitor, self.get, self.post)
        self.service.add_batch = lambda body: self.post("queue/item/add/batch", body)
        self.logins = []
        login = self.service.login

        async def choices():
            return dict(cycle="2026-3", commissioning=[dict(id="444444", title="New detector")], proposals=[
                dict(id="111111", title="Solar cells: a rather long title that needs more than one line in the list of proposals", pi="Cy Fox", team=[], safs=[], saf_ok=False),
                dict(id="222222", title="Block copolymers", pi="Ann Lee", team=["Bo Ek"], safs=[{}], saf_ok=True)])

        async def details(number):
            return dict(id=number, title="Quantum dots", pi="Ann Lee", team=["Bo Ek"], type="General User", cycles=["2026-3"], locked=False,
                        safs=[dict(id="9", status="approved", here=True)], saf_ok=True, folders=["/nsls2/data/pass-654321"])

        def sign_in(numbers=None):
            self.logins.append(numbers)
            login.state = dict(state="waiting", url="/browser?signin", code="ABCD-1234", message="")
        login.choices, login.start, login.details = choices, sign_in, details
        self.service.store = SimpleNamespace(read=lambda db, *keys: [
            {"data_session": "pass-123", "username": "someone", "data_sessions_authorized": ["pass-123", "pass-654321"], "swaxsstatus:direct_beam": self.direct}.get(k) for k in keys])
        self.shutter, self.direct = "closed", None
        self.service.get_camera = lambda: self
        self.epics_cfg = SimpleNamespace(camera_prefix="side:")
        self.config = SimpleNamespace(ui=SimpleNamespace(display_max_dim=1280))
        self.pvs = {}
        for prefix, shown, boxes in [("side:", 4, {2: (300, 300, 60, 30), 4: (465, 396, 30, 8)}),
                                     ("top:", 4, {1: (100, 398, 760, 10), 4: (470, 390, 25, 25)})]:
            self.pvs.update({prefix + "cam1:SizeX_RBV": 960, prefix + "cam1:SizeY_RBV": 720,
                             prefix + "Pva1:NDArrayPort_RBV": "PS1", prefix + "Trans1:Type": "None"})
            for n, box in boxes.items():
                self.pvs.update({f"{prefix}Over1:{n}:{f}_RBV": v for f, v in zip(overlays.FIELDS.values(), box)})
                self.pvs[f"{prefix}Over1:{n}:Use_RBV"] = "Yes" if n == shown else "No"
                self.pvs[f"{prefix}Over1:{n}:Name_RBV"] = f"Mark {n}"
        monkeypatch.setattr(readbacks, "read_many", lambda pvs: {k: self.pvs.get(pv) for k, pv in pvs.items()})
        monkeypatch.setattr(overlays, "put", self.put)
        self.service.get_top = lambda: self.top
        self.calibrated, self.asked = {}, []

        async def start(*args):
            self.asked.append(args)
            self.calibrated = {"piezo": dict(made="today")}
        monkeypatch.setattr(self.service.calibrator, "start", start)
        self.top = SimpleNamespace(
            image=lambda: picture(2, "#b7b7b7"), detail=self.detail, exposure_readback=lambda: 0.05, config=self.config,
            epics_cfg=SimpleNamespace(camera_prefix="top:"),
            preview=self.top_preview, read_xy=lambda stack: [1200.0, 5000.0],
            status=lambda: dict(exposure=0.05, calibrated=self.calibrated, overlays=overlays.read("top:", (1, 4), 1280)))
        records = {
            "schema_version": 1, "magazine": {"holder_ids": ["h"], "measurement_holder_id": "h"},
            "holder:h": {"id": "h", "name": "Bar 1", "sample_ids": ["film"]},
            "sample:film": {"id": "film", "name": "Film A", "holder_id": "h", "updated": 1.0, "md": {},
                            "nominal": dict(frame="lab", piezo_x=1150, piezo_y=-300, piezo_z=5000)},
        }
        self.redis = MemoryRedis()
        for key, record in records.items():
            self.redis.set(PREFIX + key, json.dumps(record))
        self.service.bookmarks = SampleBook(self.redis)
        self.pose = dict(POSE)
        monkeypatch.setattr(acquire_service, "read_pose", lambda camera: dict(self.pose))
        monkeypatch.setattr(acquire_service, "microscope_status", self.microscope)
        monkeypatch.setattr(acquire_service, "beamline_status", self.beamline)
        monkeypatch.setenv("QSERVER_HTTP_SERVER_API_KEY", "fixture-key")
        monkeypatch.setenv("QSERVER_HTTP_SERVER_URI", "https://queue.invalid")
        client = httpx.Client(transport=httpx.MockTransport(self.http))
        forward = qserver.forward
        monkeypatch.setattr(qserver, "forward", lambda _, op, body: forward(client, op, body))

    def microscope(self, camera):
        marks = overlays.read("side:", overlays.ON_AXIS, 1280)
        beam = overlays.active(marks)
        return dict(
            shutter="Not Open", attenuation=12.5, pose=dict(self.pose), center=beam and beam["center"],
            beam_size=beam and beam["size"], overlays=marks, size=[960, 720], matrix=[[1, 0], [0, 1]], huber_matrix=[[1000, 0], [0, 1000]],
            units="um", max_points=1000)

    def put(self, pv, value):
        if pv.endswith(":Use"):
            value = "Yes" if value else "No"
        else:
            pv = pv.replace("ROI", "Over1:").replace("MinX", "PositionX").replace("MinY", "PositionY")
        self.pvs[pv + "_RBV"] = value

    def image(self):
        return picture(1, "#d9c27a")

    def detail(self, region):
        self.region = region
        x, y, width, height = region
        return picture(1, "#d9c27a").crop((x, y, x + width, y + height)).resize((width * 3, height * 3))

    def exposure_readback(self):
        return 0.02

    def preview(self, stack, x, y, width, height):
        self.clicked.append([x, y])
        return dict(stack=stack, x=x, y=y, center=[480, 400], chi=0.0, dx=480 - x, dy=400 - y, units="um")

    def top_preview(self, stack, x, y, width, height):
        return dict(stack=stack, x=x, y=y, center=[482, 402], chi=0.0, dx=482 - x, dy=402 - y, units="um")

    def read_xy(self, stack="piezo"):
        return [self.pose["piezo_x"], self.pose["piezo_y"]]

    def close(self):
        pass

    async def chamber_active(self):
        return self.chamber == "pumping"

    def beamline(self, store):
        return dict(
            ring_current=400.2, ring_mode="Operations", beam_monitor=55.1, energy=16100.0, attenuation=12.5,
            waxs_arc=0.0, shutters=dict(front_end="open", photon=self.shutter, fast="open" if self.direct or self.running else "closed"),
            direct_beam=self.direct,
            linkam=dict(temperature=24.6, setpoint=25.0, rate=10.0, heating=True),
            chamber=dict(state=self.chamber, pressure=0.0018), detectors=dict(saxs="Idle", waxs="Idle"),
            scan=dict(plan="acquire", sample_name="Film A", scan_id=7) if self.running else None,
            proposal="pass-123", project="film", timestamp=0)

    def status(self):
        return dict(
            manager_state="executing_queue" if self.running else "idle",
            re_state="running" if self.running else "idle", worker_environment_exists=True,
            worker_environment_state="executing_plan" if self.running else "idle",
            running_item_uid="now" if self.running else None, items_in_queue=0,
            worker_background_tasks=self.background, queue_autostart_enabled=False,
            plan_queue_mode={"ignore_failures": False}, plan_queue_uid=str(self.running),
            plan_history_uid=str(len(self.sent)))

    def payload(self, path):
        past = dict(name="count", item_uid="past", item_type="plan", user="smi", user_group="gui", kwargs={"num": 1},
                    result=dict(exit_status="completed", run_uids=["fixture-b"], scan_ids=[2], time_start=1796300000,
                                time_stop=1796300060, msg="", traceback=""))
        return {
            **self.allowed, "status": self.status(), "history/get": {"items": [past, *self.sent]},
            "queue/get": {"items": [], "plan_queue_uid": str(self.running),
                          "running_item": dict(name="acquire", item_uid="now") if self.running else {}},
            "re/runs/active": {"run_list": []},
            "console_output_update": {"last_msg_uid": "1", "console_output_msgs": []},
        }[path]

    async def get(self, path, body=None):
        if path == "task/result":
            return dict(status="completed", result=dict(success=True, return_value=""))
        return self.payload(path)

    async def post(self, path, body):
        self.posted.append(path)
        if path == "function/execute":
            self.posted[-1] = name = body["item"]["name"]
            if name.startswith("direct_beam_"):
                self.direct = None if name.endswith("close") else dict(active=True, since=time.time(), until=time.time() + 1800, by="finch", problem="")
            self.shutter = {"shutter_open_now": "open", "shutter_close_now": "closed"}.get(name, self.shutter)
            return {"task_uid": name}
        if path == "queue/item/add/batch":
            self.batch = body["items"]

    async def immediate(self, item):
        saved = dict(item, item_uid=f"sent-{len(self.sent)}", result=dict(
            exit_status="completed", run_uids=["fixture-a"] if item["name"] == "count" else [], scan_ids=[], time_start=1796300100, time_stop=1796300101,
            msg="", traceback=""))
        self.sent.append(saved)
        return {"item": saved}

    def http(self, request):
        return httpx.Response(200, json={"success": True, **self.payload(request.url.path.removeprefix("/api/"))})


def test_control_and_analysis_windows(monkeypatch, tmp_path, firefox):  # noqa: F811
    monkeypatch.setenv("SMI_BROWSER_CACHE_DIR", str(tmp_path / "data"))
    password = secrets.token_hex(16)
    app, ws = fixture_app(monkeypatch, password, application)
    ws.catalog["fixture-a"].metadata["start"]["sample_id"] = "film"
    beamline = Beamline(monkeypatch)
    app.state.acquisition = beamline.service

    def js(code, *args):
        return firefox("ExecuteScript", dict(script=code, args=args, newSandbox=True, sandbox="default"))["value"]

    def press(text, dialog=None):
        """Press a button, and answer the dialog it should raise."""
        find = """const b=[...document.querySelectorAll('button')].find(b =>
            (b.textContent.trim() === arguments[0] || b.getAttribute('aria-label') === arguments[0]) && !b.disabled);"""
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

    def fill(label, value):
        js("""const input=document.querySelector(`[aria-label="${arguments[0]}"]`);
            Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(input,arguments[1]);
            input.dispatchEvent(new Event('input',{bubbles:true}));""", label, value)

    def shows(text):
        return js("return document.body.innerText.includes(arguments[0])", text)

    def in_queue(code):
        return js("const doc=document.querySelector('iframe')?.contentDocument; if(!doc) return null;" + code)

    def shot(name):
        if folder := os.environ.get("FINCH_SCREENSHOTS"):
            data = firefox("TakeScreenshot", {"full": False})["value"]
            Path(folder, name + ".png").write_bytes(base64.b64decode(data))

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        home = f"http://127.0.0.1:{sock.getsockname()[1]}/browser"
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        worker.start()
        try:
            until(lambda: server.started)
            firefox("SetWindowRect", dict(width=2560, height=1400))
            firefox("Navigate", {"url": f"{home}?window=control"})
            until(lambda: shows("Cameras and sample position"))
            assert app.state.opened == 1  # unlocked by itself: same computer and account
            monkeypatch.setattr("local_account.same_account", lambda request: False)
            assert not js("return !!document.querySelector('#scan-panel')")
            until(lambda: js("return document.querySelectorAll('.camera-page img').length === 2"))
            until(lambda: shows("400 mA") and shows("16.1 keV") and shows("Idle"))
            assert js("return document.querySelectorAll('.status-shutters .gate.open').length") == 1
            assert js("return document.documentElement.scrollWidth <= innerWidth + 1")
            assert js("""return [...document.querySelectorAll('.camera-side > *, .zoom-view')]
                .every(el => el.getBoundingClientRect().bottom <= innerHeight)""")
            shot("control")
            press("Show the top-down camera large")
            until(lambda: shows("Look only"))
            until(lambda: js("return document.querySelectorAll('.camera-main > div .beam-path, .camera-main > div .beam-mark rect').length === 2"))
            assert shows("now 0.05 s") and not shows("now 0.02 s")
            fill("Top-down camera brightness (s)", "0.1")
            press("Set")
            until(lambda: beamline.sent and beamline.sent[-1]["args"] == ["oav2_acquire_time", 0.1])
            shot("top-down")
            # Staff calibrate by clicking a feature; then a click previews and a second one moves X and Z.
            click = """const img=document.querySelector('.camera-main > div .camera'), r=img.getBoundingClientRect();
                setTimeout(() => img.dispatchEvent(new MouseEvent('click', {bubbles: true, detail: 1,
                    clientX: r.left + r.width / 2, clientY: r.top + r.height / 2})));"""
            assert not js("return [...document.querySelectorAll('button')].some(b => b.textContent.startsWith('Calibrate'))")
            press("Staff tools", "really beamline staff")
            press("Calibrate piezo")
            until(lambda: shows("Click a corner"))
            js(click)
            until(lambda: alert("up to ±1000 µm"))
            firefox("AcceptAlert", {})
            until(lambda: beamline.asked)
            assert beamline.asked[0][0] == "piezo" and beamline.asked[0][3:] == ((960, 720), 1000)
            until(lambda: shows("Calibrated for the piezo today"))
            js(click)
            until(lambda: js("return !!document.querySelector('.camera-main > div .move-mark')"))
            sent = len(beamline.sent)
            until(lambda: js("return !document.querySelector('.axis-pair button').disabled"))
            js(click)
            until(lambda: len(beamline.sent) > sent)
            assert beamline.sent[-1]["name"] == "move_piezo_xz"
            assert beamline.sent[-1]["args"] == pytest.approx([1200, 5000, 2, 42], abs=1)
            until(lambda: js("return !document.querySelector('.axis-pair button').disabled"))
            # The data collection login: commissioning is for staff and alone; the code comes from the command.
            js("document.querySelector('.status-item [aria-label^=Proposal]').click()")
            press("Log in to take data…")
            assert not js("return !!document.querySelector('.reading-login')")  # that login is for Analysis
            until(lambda: shows("Logged in: someone"))
            assert shows("staff must post the SAF of each experiment") and shows("does not mean that it is posted")
            press("Use 654321", "staff must post the SAF")
            until(lambda: beamline.posted and beamline.posted[-1] == "proposal_swap")
            js("[...document.querySelectorAll('.login-named .scan')].find(b => b.textContent.includes('654321')).click()")
            until(lambda: shows("Ann Lee") and shows("/nsls2/data/pass-654321") and shows("9 approved"))
            shot("proposal-details")
            fill("Find a proposal", "lee copol")
            until(lambda: js("return document.querySelectorAll('.login-list li label').length") == 1)
            fill("Find a proposal", "")
            until(lambda: js("return document.querySelectorAll('.login-list li label').length") == 2)
            tick = """[...document.querySelectorAll('.login-panel label')].find(l => l.textContent.includes(arguments[0])).querySelector('input').click()"""
            js(tick, "Commissioning (one")
            until(lambda: shows("New detector"))
            js(tick, "Commissioning (one")
            until(lambda: shows("Block copolymers"))
            js(tick, "Solar cells")
            js(tick, "Block copolymers")
            js("document.querySelector('[aria-label=\"Start with 222222\"]').click()")
            shot("login")
            main = firefox("GetWindowHandle", {})["value"]
            before = set(firefox("GetWindowHandles", {}))
            # A real click: the browser opens no window for a scripted one.
            x, y = js("""const b=document.querySelector('.login-panel .primary'); b.scrollIntoView({block: 'center'});
                const r=b.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2].map(Math.round)""")
            firefox("PerformActions", {"actions": [{"type": "pointer", "id": "mouse", "parameters": {"pointerType": "mouse"}, "actions": [
                {"type": "pointerMove", "x": x, "y": y}, {"type": "pointerDown", "button": 0}, {"type": "pointerUp", "button": 0}]}]})
            until(lambda: shows("ABCD-1234"))
            assert beamline.logins == [["222222", "111111"]]
            shot("login-code")
            # The code is copied in the sign-in window itself, which then goes on to Microsoft's address.
            popup = until(lambda: next(iter(set(firefox("GetWindowHandles", {})) - before), None))
            firefox("SwitchToWindow", {"handle": popup})
            until(lambda: shows("ABCD-1234") and js("return document.activeElement.textContent") == "Copy code and continue")
            assert shows("Data taking login")
            shot("login-popup")
            firefox("PerformActions", {"actions": [{"type": "key", "id": "keys", "actions": [
                {"type": "keyDown", "value": "\ue007"}, {"type": "keyUp", "value": "\ue007"}]}]})
            until(lambda: "signin" in firefox("GetCurrentURL", {})["value"])
            firefox("SwitchToWindow", {"handle": main})
            js("""const box=document.querySelector('[aria-label="New project name"]'); box.focus()""")
            firefox("PerformActions", {"actions": [{"type": "key", "id": "keys", "actions": [
                {"type": "keyDown", "value": "\ue009"}, {"type": "keyDown", "value": "v"}, {"type": "keyUp", "value": "v"}, {"type": "keyUp", "value": "\ue009"}]}]})
            until(lambda: js("return document.querySelector('[aria-label=\"New project name\"]').value") == "ABCD-1234")
            fill("New project name", "")
            js("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}))")
            until(lambda: not shows("ABCD-1234"))
            js("document.querySelector('.status-item [aria-label^=Proposal]').click()")
            until(lambda: shows("ABCD-1234"))  # still under way
            beamline.service.login.state = dict(state="done", message="Activated experiment with data session pass-222222 by someone")
            until(lambda: shows("Activated experiment") and shows("The project name did not change"))
            until(lambda: popup not in firefox("GetWindowHandles", {}))
            js("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}))")
            press("Hide staff tools")
            press("Show the on-axis camera large")

            # The beam mark is the camera overlay: choosing one moves the mark, and nudging writes it.
            centre = "return document.querySelector('.microscope .beam-mark ellipse')?.getAttribute('cx')"
            until(lambda: js(centre) == "480")
            press("Mark 2")
            until(lambda: js(centre) == "330")
            assert not js("return !!document.querySelector('[aria-label=\"Beam mark right\"]')")  # staff change marks
            press("Staff tools", "really beamline staff")
            press("Beam mark right")
            until(lambda: js(centre) == "335")
            assert beamline.pvs["side:Over1:2:PositionX_RBV"] == 305
            press("Hide staff tools")

            # Zoomed in, a click still means the pixel under the pointer, and a drag is not a click.
            for _ in range(4):
                press("Zoom in")
            until(lambda: js("return document.querySelector('.zoom-detail')?.naturalWidth > 0"))
            shot("zoomed")
            seen = js("""const img = document.querySelector('.microscope .camera'), r = img.getBoundingClientRect();
                const v = document.querySelector('.microscope .zoom-view').getBoundingClientRect();
                const x = v.left + v.width * .7, y = v.top + v.height * .4;
                img.dispatchEvent(new MouseEvent('click', {bubbles: true, detail: 1, clientX: x, clientY: y}));
                return [(x - r.left) * 960 / r.width, (y - r.top) * 720 / r.height];""")
            until(lambda: beamline.clicked)
            assert beamline.clicked[-1] == pytest.approx(seen, abs=0.2) and 480 < seen[0] < 560
            left, top = js("""const r = document.querySelector('.microscope .zoom-view').getBoundingClientRect();
                return [Math.round(r.left), Math.round(r.top)]""")
            before = js("return document.querySelector('.microscope .scope-frame').style.left")

            def mouse(*steps):
                firefox("PerformActions", {"actions": [{"type": "pointer", "id": "mouse", "parameters": {
                    "pointerType": "mouse"}, "actions": list(steps)}]})

            def move(x):
                return {"type": "pointerMove", "origin": "viewport", "x": left + x, "y": top + 200, "duration": 50}

            down, up = ({"type": kind, "button": 0} for kind in ("pointerDown", "pointerUp"))
            mouse(move(300), down, move(250), move(200), up)
            assert js("return document.querySelector('.microscope .scope-frame').style.left") != before
            mouse(move(320), down, up)
            until(lambda: len(beamline.clicked) > 1)
            assert len(beamline.clicked) == 2  # the real click, not the drag
            press("Whole image")
            until(lambda: not js("return !!document.querySelector('.zoom-detail')"))

            # A typed position and a beamline setting, each confirmed; crossing 4 keV sends nothing.
            fill("X target (µm)", "1500")
            press("Move X", "from 1200 to 1500")
            until(lambda: len(beamline.sent) == 3)
            assert beamline.sent[-1]["args"] == ["sample_piezo_x", 1500]
            fill("Energy target (eV)", "3000")
            press("Move Energy", "Ask beamline staff")
            assert len(beamline.sent) == 3

            # A pump leaves sample moves available; another background task does not.
            beamline.chamber, beamline.background = "pumping", 1
            until(lambda: shows("Pumping"))
            press("↑ Up")
            until(lambda: len(beamline.sent) == 4)
            beamline.chamber = "pumped"
            until(lambda: js("return document.querySelector('.axis-pair button').disabled"))
            beamline.background = 0

            # The shutter, then the chamber and Linkam on their own page.
            press("Open shutter")
            until(lambda: shows("Shutter open"))
            assert beamline.posted[-1] == "shutter_open_now"
            beamline.running = True
            until(lambda: js("return !!document.querySelector('.queue-bar.running')"))  # the queue bar has seen it
            threading.Event().wait(1.5)  # and the page, which asks on its own
            press("Close shutter")
            until(lambda: shows("After this step, and pause the scan"))
            assert beamline.posted[-1] == "shutter_open_now"
            press("Keep open")
            beamline.running = False

            # Staff hold the fast shutter open; hiding the staff tools closes it.
            press("Staff tools", "really beamline staff")
            press("Open the fast shutter…", "Is the YAG in")
            until(lambda: shows("FAST SHUTTER OPEN") and shows("30 more minutes"))
            shot("direct-beam")
            press("Hide staff tools")
            until(lambda: not shows("FAST SHUTTER OPEN"))
            assert beamline.posted[-1] == "direct_beam_close" and beamline.direct is None
            beamline.running = True
            press("Environment")
            until(lambda: shows("24.6 °C"))
            press("Vent after the queue, then pause", "safe for air")
            until(lambda: shows("Vent added"))
            assert [i["name"] for i in beamline.batch] == ["start_vent", "queue_stop"]
            beamline.running = False
            press("Vent now", "safe for air")
            until(lambda: beamline.sent[-1]["name"] == "start_vent")
            until(lambda: js("return document.querySelectorAll('.trend polyline').length === 2"))
            shot("environment")
            until(lambda: shows("vent: Done"))
            press("Turn off")
            until(lambda: beamline.sent[-1]["name"] == "linkam_off")

            # Users see the queue without the staff tools, and can stop a scan.
            press("Queue")
            until(lambda: in_queue("return doc.body?.textContent.includes('Messages while measuring')"))
            assert not in_queue("return doc.body.innerText.includes('Close worker environment')")
            beamline.running = True
            until(lambda: js("return [...document.querySelectorAll('.queue-bar button')].some(b => b.textContent === 'Stop now…' && !b.disabled)"))
            shot("scan-running")
            beamline.running = False

            # A finished scan opens in Analysis, in a second window that needs no password.
            until(lambda: in_queue("return doc.querySelectorAll('aside li').length > 1"))
            in_queue("[...doc.querySelectorAll('aside li')].filter(b => b.textContent.includes('Image')).pop().click()")
            opener = "[...doc.querySelectorAll('button')].find(b => b.textContent === 'Open in Analysis')"
            until(lambda: in_queue(f"return !!{opener}"))
            shot("history")
            control = firefox("GetWindowHandle", {})["value"]
            # A separate tab, as from a middle click or a pasted address: it starts without the key.
            js("window.open('/browser?window=analysis', '_blank', 'noopener')")
            handles = until(lambda: len(h := firefox("GetWindowHandles", {})) > 1 and h)
            analysis = next(h for h in handles if h != control)
            firefox("SwitchToWindow", {"handle": analysis})
            until(lambda: shows("SMI Analysis") and shows("Scan results"))
            assert not shows("Staff tools") and not shows("Show sample list")
            firefox("SwitchToWindow", {"handle": control})
            in_queue(f"{opener}.click()")
            firefox("SwitchToWindow", {"handle": analysis})
            until(lambda: js("return document.querySelector('.selected-scans > span')?.title") == "fixture-b")

            # From a sample to its scans, and from a scan back to its sample.
            firefox("SwitchToWindow", {"handle": control})
            press("Camera")
            js("document.querySelector('[aria-controls=bookmark-panel]').click()")
            until(lambda: js("const s=document.querySelector('.bookmark-list .scan'); s?.click(); return !!s"))
            until(lambda: js("return document.querySelectorAll('.sample-runs li').length === 1"))
            shot("bookmark")
            js("document.querySelector('.sample-runs button').click()")
            firefox("SwitchToWindow", {"handle": analysis})
            until(lambda: js("return document.querySelector('.selected-scans > span')?.title") == "fixture-a")
            shot("analysis")
            # Measure the samples on the holder with an arc series.
            firefox("SwitchToWindow", {"handle": control})
            press("Experiment")
            press("Choose all 1 placed on Bar 1")
            js("const s=document.querySelector('[aria-label=\"At each sample\"]'); s.value='arc'; s.dispatchEvent(new Event('change',{bubbles:true}))")
            until(lambda: js("return !!document.querySelector('[aria-label=\"WAXS angles (°)\"]')"))
            press("Check the plan")
            until(lambda: shows("1 scan, 2 images"))
            shot("measure")
            press("Add this scan to the queue")
            until(lambda: shows("Added 1 scan."))
            assert [i["name"] for i in beamline.batch] == ["shopen", "load_sample", "acquire_from_spec", "shclose"]
            assert beamline.batch[2]["args"][0]["axes"][0]["device"] == "waxs"
            press("Camera")

            # A quick shot, recorded as the chosen sample, opens from where it was taken.
            firefox("SwitchToWindow", {"handle": control})
            press("Both")
            press("Measure now")
            until(lambda: beamline.sent[-1]["name"] == "count")
            assert beamline.sent[-1]["args"] == [["pil2M", "pil900KW"]]
            assert beamline.sent[-1]["kwargs"] == {"num": 1, "md": {"sample_name": "snapshot"}}
            press("View")
            firefox("SwitchToWindow", {"handle": analysis})
            press("Show sample in Control")
            firefox("SwitchToWindow", {"handle": control})
            until(lambda: shows("Selected Film A in the sample list."))

            # Unlocking one window unlocks another that is waiting.
            for handle in (control, analysis):
                firefox("SwitchToWindow", {"handle": handle})
                js("document.querySelector('.account').open = true")
                press("Lock workstation")
                until(lambda: shows("Workstation password"))
            fill_password = """const input=document.querySelector('input[type=password]');
                Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(input,arguments[0]);
                input.dispatchEvent(new Event('input',{bubbles:true}));"""
            js(fill_password, password)
            press("Unlock")
            until(lambda: shows("SMI Analysis") and not shows("Workstation password"))
            firefox("SwitchToWindow", {"handle": control})
            until(lambda: shows("SMI Control") and not shows("Workstation password"))

            # The plain address in two windows also links, by what each one shows.
            for handle, side in ((control, "Control"), (analysis, "Analysis")):
                firefox("SwitchToWindow", {"handle": handle})
                firefox("Navigate", {"url": home})
                until(lambda: shows("Use two windows"))
                js("[...document.querySelectorAll('.workspace-modes a')].find(a => a.textContent.trim() === arguments[0])?.click()", side)
            assert js("return document.querySelector('.workspace-modes a').getAttribute('href')") == "/browser?window=control"
            firefox("SwitchToWindow", {"handle": control})
            until(lambda: shows("Cameras and sample position"))
            js("document.querySelector('[aria-controls=bookmark-panel]').click()")
            until(lambda: js("const s=document.querySelector('.bookmark-list .scan'); s?.click(); return !!s"))
            until(lambda: js("return document.querySelectorAll('.sample-runs li').length === 1"))
            js("document.querySelector('.sample-runs button').click()")
            firefox("SwitchToWindow", {"handle": analysis})
            until(lambda: js("return document.querySelector('.selected-scans > span')?.title") == "fixture-a")
            firefox("SwitchToWindow", {"handle": control})
            assert shows("Cameras and sample position")
        except BaseException:
            print(js("return document.body.innerText")[:3000], json.dumps(beamline.sent)[:1500])
            shot("failure")
            raise
        finally:
            server.should_exit = True
            worker.join(12)
