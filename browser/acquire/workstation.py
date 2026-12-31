"""Workstation monitor with explicitly bound immediate QueueServer controls."""

import asyncio
import json
import math
import time
from urllib.parse import urlsplit
from uuid import uuid4

import numpy as np
from PIL import Image
from tornado.httpclient import AsyncHTTPClient, HTTPRequest, HTTPClientError

from .addresses import BOOK
from .commissioning import Refused, Rejected, idle_blocker, reason
from .describe import describe
from .fates import blocks_of, fates_of
from .progress import Progress
from .queue_controls import available


def needs_alignment(item):
    args = item.get("args") or [None]
    return item.get("name") == "acquire_from_spec" and isinstance(args[0], dict) and bool(args[0].get("if_aligned"))


def summarize(item):
    result = item.get("result") or {}
    return {
        "uid": item.get("item_uid"),
        "name": item.get("name"),
        # The worker ends the scan of a film that could not be aligned without a run.
        "outcome": "skipped" if result.get("exit_status") == "completed" and not result.get("run_uids") and not result.get("scan_ids") and needs_alignment(item) else result.get("exit_status"),
        "message": reason(result),
        "started": result.get("time_start"),
        "finished": result.get("time_stop"),
        "scan_ids": (result.get("scan_ids") or [])[-1:],
        "run_uids": (result.get("run_uids") or [])[-1:],
        **describe(item),
    }


def read_error(exc):
    return f"HTTP {exc.code}" if isinstance(exc, HTTPClientError) else type(exc).__name__


class QueueMonitor:
    """One monitor per workstation process; browser tabs share cached snapshots."""

    def __init__(self, get, controls=None):
        self.get = get
        self.controls = controls
        self.queue_controls = None
        self.state = {
            "mode": "live monitor",
            "connected": False,
            "queue": [],
            "history": [],
            "errors": {},
        }
        self.versions = {}
        self.unavailable = {}
        self.progress, self.console_failed = Progress(), -math.inf

    async def follow_console(self, uid):
        """The last console line, and the image the table has reached. A console that cannot be read is tried again later."""
        if time.monotonic() - self.console_failed < 30:
            return
        self.progress.item(uid)
        try:
            reply = await self.get("console_output_update", {"last_msg_uid": self.progress.cursor})
            if reply.get("last_msg_uid") and reply["last_msg_uid"] != self.progress.cursor:
                self.progress.feed("".join(m["msg"] for m in reply.get("console_output_msgs") or []), reply["last_msg_uid"])
            self.state["progress"] = self.progress.state()
        except Exception:
            self.console_failed, self.state["progress"] = time.monotonic(), None
            self.progress = Progress()

    async def read(self, path):
        if path in self.unavailable:
            raise HTTPClientError(self.unavailable[path])
        try:
            return await self.get(path)
        except HTTPClientError as exc:
            if 400 <= exc.code < 500 and exc.code != 429:
                # Retrying a denied/missing endpoint does not repair credentials or versions.
                self.unavailable[path] = exc.code
            raise

    async def refresh(self):
        state = self.state
        errors = {}
        try:
            status = await self.read("status")
        except (OSError, HTTPClientError, ValueError) as exc:
            state.update(connected=False, idle=False, errors={"status": read_error(exc)})
            return
        blocker = await self.controls.motion_blocker(status) if self.controls else idle_blocker(status)
        state.update(
            queue_actions=available(status),
            stop_pending=status.get("queue_stop_pending"),
            pause_pending=status.get("pause_pending"),
        )
        state.update(
            connected=True,
            worker_open=status.get("worker_environment_exists"),
            autostart=status.get("queue_autostart_enabled"),
            ignore_failures=(status.get("plan_queue_mode") or {}).get("ignore_failures"),
            idle=blocker is None,
            idle_blocker=blocker,
            manager=status.get("manager_state"),
            re=status.get("re_state"),
            environment=status.get("worker_environment_state"),
            count=status.get("items_in_queue"),
            updated=time.time(),
        )
        revision = (status.get("plans_allowed_uid"), status.get("devices_allowed_uid"))
        if self.controls and (self.controls.caps is None or self.versions.get("caps") != revision):
            try:
                await self.controls.discover()
                self.versions["caps"] = revision
            except (OSError, HTTPClientError, KeyError, ValueError) as exc:
                self.controls.caps = None
                errors["capabilities"] = read_error(exc)
        for name, path, version in [
            ("queue", "queue/get", "plan_queue_uid"),
            ("history", "history/get", "plan_history_uid"),
        ]:
            uid = status.get(version)
            if uid and self.versions.get(name) == uid:
                continue
            try:
                data = await self.read(path)
                items = data["items"]
                if name == "history" and self.controls:
                    self.controls.reconcile(items)
                if name == "history":
                    state["fates"] = fates_of([summarize(i) for i in items])
                state[name] = [
                    summarize(i)
                    for i in (items[:100] if name == "queue" else reversed(items[-100:]))
                ]
                if name == "queue":
                    # The list is cut, the numbers are not.
                    known = [describe(i) for i in items]
                    state.update(scans=sum(bool(d["data"]) for d in known), scan_seconds=sum(d["seconds"] or 0 for d in known),
                                 blocks=blocks_of(items, known), waiting_ids=[d["sample_id"] for d in known if d["data"] and d["sample_id"]])
                    running = data.get("running_item") or {}
                    # Bind buttons to the list actually displayed, not a newer status poll.
                    state.update(
                        running=running.get("name"),
                        running_uid=running.get("item_uid"),
                        running_item=summarize(running) if running.get("item_uid") else None,
                        queue_revision=data.get(version),
                    )
                self.versions[name] = data.get(version)
            except (OSError, HTTPClientError, KeyError, ValueError) as exc:
                errors[name] = read_error(exc)
        await self.follow_console(status.get("running_item_uid"))
        state["errors"] = errors


def live_transport(uri, key):
    parts = urlsplit(uri)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
        or not key
    ):
        raise ValueError("Configure an HTTPS QueueServer URI and workstation API key")
    root = uri.rstrip("/")
    if not root.endswith("/api"):
        root += "/api"
    client = AsyncHTTPClient(force_instance=True, max_buffer_size=8 * 1024 * 1024)

    async def request(path, body=None, method=None):
        request = HTTPRequest(
            f"{root}/{path}",
            headers={"Authorization": f"ApiKey {key}", "Content-Type": "application/json"},
            method=method or ("GET" if body is None else "POST"),
            allow_nonstandard_methods=method == "GET",
            body=None if body is None else json.dumps(body),
            follow_redirects=False,
            connect_timeout=2,
            request_timeout=5,
        )
        response = await client.fetch(request)
        data = json.loads(response.body)
        if not isinstance(data, dict):
            raise ValueError("Malformed response")
        if data.get("success") is False:
            reason = str(data.get("msg") or "QueueServer rejected request")
            raise Rejected(reason.replace(key, "[redacted]")[:500])
        return data

    async def get(path, body=None):
        # The server reads the task of task/result from the body of a GET.
        return await request(path, body, "GET" if body is not None else None)

    async def post(path, body):
        try:
            result = await request(path, body)
            if result.get("success") is not True:
                raise ValueError("Missing acknowledgement")
            return result
        except HTTPClientError as exc:
            if exc.code in {400, 401, 403, 404, 405, 422}:
                raise Rejected(f"HTTP {exc.code}: request rejected") from exc
            raise OSError("Manager response unavailable") from exc

    async def immediate(item):
        return await post("queue/item/execute", {"item": item})

    return get, immediate, post, client.close


class TopCamera:
    """The view from above: sample X and Z. Clicks need a calibration made with this camera."""

    def __init__(self, config, calibrations):
        from .camera import CameraStream, top_camera

        self.config, self.calibrations = config, calibrations
        cfg = top_camera(self.config)
        if cfg is None:
            raise ValueError("No top_camera section in the camera settings")
        self.epics_cfg = cfg
        self.pva = cfg.image_protocol == "pva"
        self.stream = CameraStream(cfg)

    def close(self):
        self.stream.close()

    def image(self):
        return display_image(self.stream, self.pva, self.config.ui.display_max_dim)

    def exposure_readback(self):
        return self.stream.exposure_readback()

    def detail(self, region):
        return display_image(self.stream, self.pva, self.config.ui.display_max_dim, region)

    def status(self):
        from . import overlays

        exposure = self.exposure_readback()
        return dict(
            exposure=exposure if math.isfinite(exposure) else None,
            calibrated=self.calibrations.read(),
            turn=self.turn(),
            overlays=overlays.read(self.epics_cfg.camera_prefix, (overlays.TOP_PATH, overlays.TOP_BEAM),
                                   self.config.ui.display_max_dim))

    def fresh_since(self, moment):
        return not self.pva or self.stream.frame_stamp() >= moment

    def turn(self):
        """Huber phi, which turns the piezo axes as seen from above. None where it is not known."""
        from .readbacks import read_numbers

        motor = self.epics_cfg.stage_motors.get("phi")
        pv = motor + ".RBV" if motor else (
            BOOK.get("huber_phi") if self.epics_cfg.camera_prefix == BOOK.get("top_camera") else None)
        return read_numbers({"phi": pv})["phi"] if pv else None

    def read_xy(self, stack="piezo"):
        from .readbacks import read_numbers

        cfg = self.epics_cfg
        motors = (cfg.piezo_motors or cfg.motors) if stack == "piezo" else cfg.stage_motors
        if not motors.get("x") or not motors.get("z"):
            raise ValueError(f"No {stack} X and Z readbacks in the camera settings")
        found = read_numbers({a: motors[a] + ".RBV" for a in "xz"})
        if None in found.values():
            raise ValueError(f"{stack} X or Z cannot be read")
        return [found["x"], found["z"]]

    def preview(self, stack, x, y, width, height):
        from . import overlays
        from .top_calibration import UNITS, click_offset

        record = self.calibrations.read().get(stack)
        if record is None:
            raise ValueError(f"Staff must calibrate this camera for the {stack} first")
        image = self.image()
        if image is None or image.size != (width, height) or not (0 <= x < width and 0 <= y < height):
            raise ValueError("Image dimensions changed or frame unavailable; click the current frame")
        marks = overlays.read(self.epics_cfg.camera_prefix, (overlays.TOP_BEAM,), self.config.ui.display_max_dim)
        if not marks:
            raise ValueError("The beam centre (ROI4) cannot be read")
        turn = self.turn()
        dx, dz = click_offset(record, (x, y), marks[0]["center"], turn)
        return dict(stack=stack, x=x, y=y, center=marks[0]["center"], chi=turn or 0.0, dx=dx, dy=dz, units=UNITS[stack])


def display_image(stream, pva, max_dim, region=None):
    """The frame as shown, or one region of it (in shown pixels) at the camera's own resolution."""
    from .camera import stride_for_max_dim

    rgb = stream.grab_rgb()
    if rgb is None or (pva and time.monotonic() - stream.frame_stamp() > 5):
        return None
    stride = stride_for_max_dim(rgb.shape[1], rgb.shape[0], max_dim)
    if region is not None:
        x, y, width, height = (v * stride for v in region)
        if min(x, y) < 0 or min(width, height) < 1 or x >= rgb.shape[1] or y >= rgb.shape[0]:
            raise ValueError("Region outside the image")
        # Whole shown pixels, also at the edge the shown image rounds up to.
        rgb = np.pad(rgb[y : y + height, x : x + width], [
            (0, max(0, y + height - rgb.shape[0])), (0, max(0, x + width - rgb.shape[1])), (0, 0)], mode="edge")
        stride = stride_for_max_dim(rgb.shape[1], rgb.shape[0], max_dim)
        # The browser stretches this to the region, so its size must divide evenly.
        while rgb.shape[1] % stride or rgb.shape[0] % stride:
            stride -= 1
    return Image.fromarray(np.ascontiguousarray(rgb[::stride, ::stride]))


class LiveCamera:
    def __init__(self, config):
        from .camera import CameraStream

        self.config = config
        cfg = self.config.epics
        self.epics_cfg = cfg
        self.chi_signals = {}
        self.xy_signals = {}
        self.display_size = None
        self.stream = CameraStream(cfg)
        self.pva = cfg.image_protocol.lower() == "pva"

    def exposure_readback(self):
        return self.stream.exposure_readback()

    def detail(self, region):
        return display_image(self.stream, self.pva, self.config.ui.display_max_dim, region)

    def close(self):
        self.stream.close()
        for signals in (self.chi_signals, self.xy_signals):
            for signal in signals.values():
                signal.destroy()

    def image(self):
        image = display_image(self.stream, self.pva, self.config.ui.display_max_dim)
        self.display_size = image.size if image else None
        return image

    def read_chi(self, stack):
        from ophyd import EpicsSignalRO

        motors = self.epics_cfg.piezo_motors if stack == "piezo" else self.epics_cfg.stage_motors
        if not motors.get("chi"):
            raise ValueError(f"No {stack} chi readback configured")
        if stack not in self.chi_signals:
            self.chi_signals[stack] = EpicsSignalRO(motors["chi"] + ".RBV", name=f"{stack}_chi")
        angle = float(
            self.chi_signals[stack].get(use_monitor=False, timeout=1, connection_timeout=1)
        )
        if not math.isfinite(angle):
            raise ValueError(f"Invalid {stack} chi readback")
        return angle

    def read_xy(self, stack="piezo"):
        from ophyd import EpicsSignalRO

        motors = self.epics_cfg.piezo_motors if stack == "piezo" else self.epics_cfg.stage_motors
        for a in ("x", "y"):
            if (stack, a) not in self.xy_signals:
                pv = motors.get(a)
                if not pv:
                    raise ValueError(f"No {stack} {a} readback configured")
                self.xy_signals[stack, a] = EpicsSignalRO(pv + ".RBV", name=f"{stack}_{a}")
        xy = [
            float(self.xy_signals[stack, a].get(use_monitor=False, timeout=1, connection_timeout=1))
            for a in ("x", "y")
        ]
        if not all(map(math.isfinite, xy)):
            raise ValueError(f"Invalid {stack} XY readback")
        return xy

    def beam_center(self):
        from . import overlays

        marks = overlays.read(self.epics_cfg.camera_prefix, overlays.ON_AXIS, self.config.ui.display_max_dim)
        beam = overlays.active(marks)
        if beam is None:
            raise ValueError("Choose one beam mark first")
        return beam["center"]

    def preview(self, stack, x, y, width, height):
        from .camera import click_delta
        from numpy.linalg import LinAlgError

        if self.pva:
            self.stream.check_route()
        if self.display_size != (width, height) or (
            self.pva and time.monotonic() - self.stream.frame_stamp() > 5
        ):
            raise ValueError(
                "Image dimensions changed or frame unavailable; click the current frame"
            )
        if stack not in ("piezo", "huber") or not (0 <= x < width and 0 <= y < height):
            raise ValueError("Invalid stack or image coordinates")
        cfg = self.config
        field = "matrix" if stack == "piezo" else "huber_matrix"
        if getattr(cfg.calibration, field) is None:
            raise ValueError("No saved on-axis calibration")
        center = self.beam_center()
        if not (0 <= center[0] < width and 0 <= center[1] < height):
            raise ValueError("The beam mark is outside this image")
        chi = self.read_chi("huber")
        if stack == "piezo":
            chi += self.read_chi("piezo")
        try:
            dx, dy = click_delta(getattr(cfg.calibration, field), (x, y), center, chi)
        except LinAlgError as exc:
            raise ValueError("Saved matrix is singular") from exc
        if not all(map(math.isfinite, (dx, dy))):
            raise ValueError("Invalid calibration result")
        return dict(
            stack=stack,
            x=x,
            y=y,
            center=center,
            chi=chi,
            dx=float(dx),
            dy=float(dy),
            units=cfg.ui.motor_units if stack == "piezo" else "mm",
        )


class ReviewedXY:
    """At most one current preview per launcher. Only the opaque ID comes back from the UI."""

    def __init__(self, limit, axes="xy"):
        self.axes = axes
        if not math.isfinite(limit) or not 0 < limit <= 10000:
            raise ValueError("--click-move-max-um must be in (0, 10000]")
        self.limit = limit
        self.current = None

    async def offer(self, camera, result, size):
        self.current = None
        stack = result['stack']
        if stack not in ('piezo', 'huber'):
            return
        huber = stack == 'huber'
        units = 'mm' if huber else 'µm'
        if result['units'] not in (('mm',) if huber else ('um', 'µm', 'μm')):
            result['move_note'] = f'Preview only: {stack} calibration must use {units}'
            return
        dx, dy = result["dx"], result["dy"]
        limit = self.limit / 1000 if huber else self.limit
        if max(abs(dx), abs(dy)) > limit:
            result["move_note"] = f"Preview exceeds the {limit:g} {units} per-axis limit"
            return
        x0, y0 = await asyncio.to_thread(camera.read_xy, stack)
        token = str(uuid4())
        self.current = (token, time.monotonic(), size, dict(result), [x0, y0, dx, dy])
        result.update(move_id=token, origin=[x0, y0], target=[x0 + dx, y0 + dy])

    async def commit(self, camera, controls, token):
        entry = self.current
        if not entry or token != entry[0]:
            raise Refused("Preview replaced or already used; click the current frame")
        self.current = None  # consume before any await; never replay on timeout
        _, stamp, size, p, args = entry
        if time.monotonic() - stamp > 30:
            raise Refused("Preview expired; click again")
        stack = p['stack']
        latest = await asyncio.to_thread(camera.preview, stack, p["x"], p["y"], *size)
        if not math.isclose(latest["chi"], p["chi"], abs_tol=0.001, rel_tol=0):
            raise Refused("The sample turned since preview; click again")
        if latest.get("center") != p.get("center"):
            raise Refused("The beam mark changed since preview; click again")
        return await controls.submit_named(
            f"move_{stack}_{self.axes}", args, value=f"ΔX {args[2]:+.4f}, Δ{self.axes[1].upper()} {args[3]:+.4f} {'mm' if stack == 'huber' else 'µm'}"
        )
