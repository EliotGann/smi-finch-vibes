"""Acquire resources hosted by the authenticated local-browser application."""

import asyncio
from collections import deque
from base64 import b64decode
from contextlib import ExitStack
from functools import partial
from io import BytesIO
import json
import math
from pathlib import Path
import time

from fastapi import HTTPException
from fastapi.responses import Response
from pydantic import ValidationError
from redis.exceptions import RedisError
from tornado.httpclient import HTTPClientError

from . import alignment, bar_photo, bars_many, beam_setup, exchanger, going_home, night, night_check, overlays, planner, shutters
from .beamline_status import HEATERS_USED, StatusStore, beamline_status, direct_beam, login_records, use_heater
from .commissioning import SETPOINTS, Commissioning, Refused, Rejected, check_setpoint, idle_blocker, pose_key
from .lights import Lights
from .notes import Notes
from .login import Login
from .proposals import ProposalAccess
from .queue_controls import QueueControls
from .readbacks import microscope_status, read_limits, read_pose
from .sample_sheet import parse
from .samples import Recall, SampleBook
from .settings import FileSettings, Settings
from .shared_redis import redis_client
from .top_calibration import Calibrator
from .user_controls import UserControls
from .workstation import LiveCamera, QueueMonitor, ReviewedXY, TopCamera, live_transport


def jpeg(camera, region=None):
    img = camera.image() if region is None else camera.detail(region)
    if img is not None:
        out = BytesIO()
        img.save(out, format="JPEG", quality=80)
        return out.getvalue()


def moved(before, after):
    """Whether a stage went further than its readback flickers."""
    return any(before.get(k) is not None and after.get(k) is not None and abs(after[k] - before[k]) > step
               for axis in "xyz" for k, step in ((f"piezo_{axis}", 1), (f"stage_{axis}", 0.001)))


APART_MM = 0.05  # coarse stage positions further apart than this are different places


class Acquisition:
    def __init__(self, backend, options):
        self.backend = backend
        self.options = options
        self.add_batch = None
        self.raw_batch = None
        self.cleanup = ExitStack()
        self.camera = self.bookmarks = self.photo_book = None
        self.camera_timeout = None
        self.cleanup.callback(self.close_camera)
        self.top = self.top_timeout = self.top_frame = None
        self.top_time = -math.inf
        self.top_lock = asyncio.Lock()
        self.cleanup.callback(self.close_top)
        self.place_book, self.pictures, self.kept_reference, self.reminding = None, beam_setup.Pictures(), None, None
        self.exchange_notes_book, self.tracker, self.exchange_seen, self.exchange_time = None, exchanger.Tracker(), None, -math.inf
        self.handover_book, self.home, self.home_task = None, None, None
        self.looks_asked = set()  # films in front of which a stop was put for somebody to look; pressing Start there is the look
        self.store = self.controls = self.settings = self.access = None
        self.notes = Notes(self)
        self.login = Login()
        self.cleanup.callback(self.login.close)
        self.trend = deque(maxlen=1800)
        self.lights = Lights()
        self.beamline_lock = asyncio.Lock()
        self.beamline = None
        self.beamline_time = -math.inf
        self.review = (
            ReviewedXY(options["click_move_max_um"])
            if options.get("click_move_max_um")
            else None
        )
        self.top_review = ReviewedXY(self.review.limit, "xz") if self.review else None
        self.calibrator = Calibrator(self.get_top, backend.controls, self.finish_command)
        self.state_lock = asyncio.Lock()
        self.frame_lock = asyncio.Lock()
        self.telemetry_lock = asyncio.Lock()
        self.telemetry = None
        self.telemetry_time = -math.inf
        self.frame_time = self.state_time = -math.inf
        self.state_interval = 0.8
        self.frame = self.exposure = None
        self.frame_pose, self.pose_wait = {}, 0.0
        self.exposure_time = 0.0

    @classmethod
    def live(cls, uri, key, options):
        get, immediate, post, close = live_transport(uri, key)
        backend = QueueMonitor(get)
        try:
            backend.controls = Commissioning(
                backend.read,
                immediate,
                exposure=options.get("exposure_device"),
                axis=options.get("jog_axis"),
                step=options.get("jog_step"),
                units=options.get("jog_units"),
                piezo_jogs=options.get("piezo_jogs"),
                huber_jogs=options.get("huber_jogs"),
                angular_step=options.get("angular_step_deg"),
            )
            if options.get("queue_controls"):
                backend.queue_controls = QueueControls(backend.read, post, backend.controls)
            service = cls(backend, options)
            service.raw_batch = partial(post, "queue/item/add/batch")
            service.add_batch = service.add_mended
            if backend.queue_controls:
                backend.queue_controls.refresh = service.as_now
                backend.queue_controls.mend = service.mend
            service.store = StatusStore()
            service.cleanup.callback(service.store.close)
            # The login that proposal_swap checks, from the RunEngine's own metadata.
            service.access = ProposalAccess(lambda: login_records(service.store, "username", "data_sessions_authorized"))
            service.controls = UserControls(backend, get, post)
            service.cleanup.callback(service.controls.cancel)
            backend.controls.chamber_active = service.chamber_active
            backend.controls.busy_with = service.exchange_blocker
        except Exception:
            close()
            raise
        service.cleanup.callback(close)
        return service

    async def chamber_active(self):
        chamber = await asyncio.to_thread(self.store.chamber)
        return (chamber or {}).get("state") in ("pumping", "venting")

    async def beamline_state(self, max_age=1):
        async with self.beamline_lock:
            if time.monotonic() - self.beamline_time >= max_age:
                self.beamline = await asyncio.to_thread(beamline_status, self.store)
                self.beamline["beamstop_check"] = await self.beamstop_check(self.beamline)
                self.beamline["exchange"] = await self.exchange_summary(self.beamline)
                self.beamline_time = time.monotonic()
                self.lights.see(self.beamline.get("timestamp") or time.time(), None if self.beamline.get("ring_current") is None else 500 if self.beamline.get("waits_for_beam") else self.beamline["ring_current"], (self.beamline.get("shutters") or {}).get("photon"))
                heaters = [self.beamline.get(k) or {} for k in ("linkam", "lakeshore")]
                self.trend.append((time.time(), *(h.get(k) for h in heaters for k in ("temperature", "setpoint"))))
            return self.beamline

    def camera_settings(self):
        if self.settings is None:
            path = self.options.get("live_camera_config")
            if path and not Path(path).expanduser().is_file():
                raise HTTPException(503, "The file given with --live-camera-config does not exist.")
            self.settings = FileSettings(Path(path).expanduser()) if path else Settings()
            self.cleanup.callback(self.settings.close)
        try:
            return self.settings.config(), self.settings
        except (OSError, RedisError) as exc:
            raise HTTPException(503, "The shared camera settings in Redis cannot be read.") from exc

    def get_top(self):
        if self.top is None:
            self.top = TopCamera(*self.camera_settings())
        if self.top_timeout:
            self.top_timeout.cancel()
        self.top_timeout = asyncio.get_running_loop().call_later(30, self.close_top)
        return self.top

    def close_top(self):
        if self.top_timeout:
            self.top_timeout.cancel()
            self.top_timeout = None
        if self.top is not None:
            self.top.close()
            self.top = self.top_frame = None
            self.top_time = -math.inf
            if self.top_review:
                self.top_review.current = None

    async def finish_command(self, timeout=180):
        """Wait for the history to show how the present worker command ended."""
        controls, deadline = self.backend.controls, time.monotonic() + timeout
        while controls.pending:
            if time.monotonic() > deadline:
                raise Refused("The worker did not report the end of a move")
            await asyncio.sleep(0.3)
            async with self.state_lock:
                await self.backend.refresh()
                self.state_time = time.monotonic()
        return controls.command or {}

    def get_camera(self):
        if self.camera is None:
            self.camera = LiveCamera(self.camera_settings()[0])
        if self.camera_timeout:
            self.camera_timeout.cancel()
        self.camera_timeout = asyncio.get_running_loop().call_later(30, self.close_camera)
        return self.camera

    def close_camera(self):
        if self.camera_timeout:
            self.camera_timeout.cancel()
            self.camera_timeout = None
        if self.camera is not None:
            self.camera.close()
            self.camera = self.frame = self.exposure = None
            self.frame_time = -math.inf
            if self.review:
                self.review.current = None

    def picture(self, camera):
        """A frame with the stage positions it was taken at, so sample marks move with the image."""
        data = jpeg(camera)
        now = time.monotonic()
        if now >= self.pose_wait:
            try:
                self.frame_pose = {k: v for k, v in read_pose(camera).items() if v is not None}
            except Exception:
                self.frame_pose = {}  # the picture is still useful without its marks
            if time.monotonic() - now > 0.3:
                self.frame_pose, self.pose_wait = {}, now + 5  # a missing readback must not hold up the picture
        return data

    def samples(self):
        if self.bookmarks is None:
            self.bookmarks = SampleBook(redis_client(2))
            self.cleanup.callback(self.bookmarks.close)
        return self.bookmarks

    def handover(self):
        if self.handover_book is None:
            self.handover_book = going_home.Handover(self.samples().client)
        return self.handover_book

    def photos(self):
        if self.photo_book is None:
            self.photo_book = bar_photo.Photos(redis_client(2))
            self.cleanup.callback(self.photo_book.close)
        return self.photo_book

    def places(self):
        if self.place_book is None:
            self.place_book = beam_setup.Places(redis_client(2))
            self.cleanup.callback(self.place_book.close)
        return self.place_book

    def reference(self):
        if self.kept_reference is None:
            self.kept_reference = beam_setup.Reference(self.places().client)
        return self.kept_reference

    async def beamstop_check(self, status):
        """The reminder after a long move of the 2M, for the status that is about to be shared. A failing Redis only means no reminder."""
        if status.get("saxs_z") is None or status.get("saxs_moving") is not False:
            return None
        try:
            published = await asyncio.to_thread(lambda: self.store.read(3, beam_setup.PUBLISHED)[0])
            ref = await asyncio.to_thread(self.reference().read, published)
        except Exception:
            return None
        key = ref and ref["at"]
        found = beam_setup.reminder(status["saxs_z"], False, ref, shown=self.reminding == key)
        self.reminding = key if found else None
        return found

    def exchange_notes(self):
        if self.exchange_notes_book is None:
            self.exchange_notes_book = exchanger.Notes(self.places().client)
        return self.exchange_notes_book

    async def exchange_view(self, status=None, max_age=0.8):
        """What the page and the banner show of the sample exchanger. One look at the exchanger and the notes serves everybody for a moment."""
        if self.exchange_seen is not None and time.monotonic() - self.exchange_time < max_age:
            return self.exchange_seen
        reading = await asyncio.to_thread(exchanger.read)
        if reading is None:
            self.exchange_seen = dict(configured=False)
        else:
            try:
                notes = self.exchange_notes()
                status = status or self.beamline or None
                catalogue = await asyncio.to_thread(self.samples().read)
                if status:
                    await asyncio.to_thread(notes.watch_chamber, (status.get("chamber") or {}).get("state"))
                kept = await asyncio.to_thread(notes.read)
                queue = self.backend.state.get("running_item") or {}
                running = dict(holder_id=queue.get("holder_id") or (queue.get("args") or [None])[0]) if queue.get("name") == "exchange_holder" else None
                moving = reading["state"] in exchanger.MOVING + exchanger.STOPPED
                if moving and not kept.get("now"):  # started by the queue or from elsewhere: note who goes and who comes
                    kept["now"] = dict(back=catalogue.get("mounted") if reading["slot"] else None, to=(running or {}).get("holder_id"), at=time.time())
                    await asyncio.to_thread(notes.set_now, kept["now"])
                if moving:  # the bar it brings, and the last step seen: a controller may clear both at a fault
                    step = exchanger.step_key(reading["step"])
                    change = {k: v for k, v in (("to", (running or {}).get("holder_id")), ("step", step)) if v and kept["now"].get(k) != v}
                    if change:
                        await asyncio.to_thread(notes.edit, lambda n: n["now"].update(change) if n.get("now") else None)
                        kept = await asyncio.to_thread(notes.read)
                history = self.backend.state.get("history") or []
                failed = next((i for i in history[:1] if i.get("name") == "exchange_holder" and i.get("outcome") not in (None, "completed", "skipped") and i.get("holder_id")), None)
                if failed and (kept.get("failed_seen") != failed["uid"]):  # an exchange of the queue failed: it is gone from the queue, so it is kept here
                    cut = dict(to=failed["holder_id"], back=None, at=time.time(), reason=failed.get("message") or failed.get("outcome"))
                    await asyncio.to_thread(notes.edit, lambda n: n.update(failed_seen=failed["uid"], interrupted=cut) if not (n.get("interrupted") and (n.get("interrupted") or {}).get("to") == cut["to"]) else n.update(failed_seen=failed["uid"]))
                    kept = await asyncio.to_thread(notes.read)
                edit, told, truth = exchanger.reconcile(reading, catalogue, kept)  # what the exchanger measured beats what somebody clicked
                if edit:
                    await asyncio.to_thread(self.samples().edit, edit, None)
                    catalogue = await asyncio.to_thread(self.samples().read, None, None, True)
                if truth and (truth != kept.get("truth") or told):
                    await asyncio.to_thread(notes.edit, lambda n: (n.update(truth=truth), n.update(told=told) if told else None))
                    kept = await asyncio.to_thread(notes.read)
                if reading["state"] in exchanger.STOPPED and kept.get("now", {}).get("to") and not kept.get("interrupted"):  # a load that was cut off is kept
                    cut = dict(to=kept["now"]["to"], back=kept["now"].get("back"), at=time.time(), reason=(reading["result"] or {}).get("reason") or reading["state"])
                    await asyncio.to_thread(notes.edit, lambda n: n.update(interrupted=cut))
                    kept = await asyncio.to_thread(notes.read)
                owner = {s["id"]: s["holder_id"] for s in catalogue.get("samples", [])}
                waiting = [i for i in self.backend.state.get("queue", []) if i.get("data")]
                digest = dict(count=len(self.backend.state.get("queue", [])), scans=len(waiting), segments=exchanger.segments(self.backend.state.get("queue", []), owner))
                if not moving and kept.get("now") and reading["state"] == "idle":
                    await self.exchange_done(reading, catalogue, kept)
                    kept = await asyncio.to_thread(notes.read)
                    catalogue = await asyncio.to_thread(self.samples().read, None, None, True)
                if (kept.get("interrupted") or {}).get("to") and reading["state"] not in exchanger.MOVING + exchanger.STOPPED:
                    here = exchanger.holders_by_place(catalogue).get(reading["slot"]) if reading["slot"] else None
                    if here and here["id"] == kept["interrupted"]["to"]:  # it is there after all
                        await asyncio.to_thread(notes.edit, lambda n: n.pop("interrupted", None))
                        kept = await asyncio.to_thread(notes.read)
                self.exchange_seen = exchanger.view(reading, catalogue, kept, running, self.tracker, status=status, queue=digest)
            except Exception as exc:
                self.exchange_seen = exchanger.broken(reading, f"The notes about the sample exchanger cannot be read: {exc}")
        self.exchange_time = time.monotonic()
        return self.exchange_seen

    async def exchange_done(self, reading, catalogue, kept):
        """An exchange has ended. The bar on the stage was set right by what the exchanger measured; when the bar it was bringing is there, the stage motors were homed."""
        here = exchanger.holders_by_place(catalogue).get(reading["slot"]) if reading["slot"] else None
        if (reading["result"] or {}).get("ok", True) and here and here["id"] == (kept.get("now") or {}).get("to"):
            await asyncio.to_thread(self.samples().edit, dict(op="homing", done=None))
        await asyncio.to_thread(self.exchange_notes().set_now, None)

    async def exchange_summary(self, status):
        """The part of it that every page needs, carried by the beamline status."""
        try:
            view = await self.exchange_view(status)
        except Exception:
            return None
        keep = ("configured", "exchange", "safe", "stage_confirmed", "on_stage", "resume", "check", "stage_unknown", "bars", "gripper", "look")
        homing = (getattr(self.bookmarks, "catalogue", None) or {}).get("homing")
        out = dict({k: view.get(k) for k in keep}, homing=homing) if view.get("configured") else dict(configured=False, homing=homing)
        if out.get("resume") and not out["resume"].get("why"):  # the button says why it cannot be used yet, before it is pressed
            why = exchanger.preflight(view, status or {}, self.backend.state.get("idle") is not False, None)
            out["resume"] = dict(out["resume"], why=why)
        return out

    async def exchange_blocker(self):
        """Why nobody else may move the stages or the WAXS arc now. Nothing of the sample exchanger is read when none is set up."""
        return exchanger.blocker(await self.exchange_view())

    def name_samples(self):
        """Going to a sample carries only its ID. The names are here once the sample list was read."""
        catalogue = getattr(self.bookmarks, "catalogue", None) or {}
        names = {s["id"]: s["name"] for s in catalogue.get("samples", [])}
        state = self.backend.state
        for item in (*state["queue"], *state["history"], state.get("running_item")):
            if item and not item.get("sample") and item.get("sample_id") in names:
                item["sample"] = names[item["sample_id"]]
            if item and item.get("exchange") and not item.get("sample"):  # the bar it brings
                item["sample"] = next((h["name"] for h in catalogue.get("holders", []) if h["id"] == item.get("holder_id")), "a bar that is no longer listed")
        for item in state["history"]:
            if item.get("data") and "dark" not in item:
                item["dark"] = self.lights.dark(item.get("started"), item.get("finished"))
        bars = {h["id"]: h["name"] for h in catalogue.get("holders", [])}
        for block in state.get("blocks", []):
            block["name"] = bars.get(block["holder_id"], "a bar that is no longer listed") if block["holder_id"] else "the bar on the stage"

    async def proposal(self):
        return (await self.beamline_state(max_age=5)).get("proposal")

    async def change_login(self, body):
        """Log in for new proposals or out, when no scan could be cut off from its proposal."""
        if body.get("cancel"):
            self.login.cancel()
            return self.login.state
        numbers = body.get("proposals") or []
        if not body.get("logout"):
            if not isinstance(numbers, list) or not 1 <= len(numbers) <= 20 or len(set(numbers)) != len(numbers) \
                    or not all(isinstance(n, str) and len(n) == 6 and n.isascii() and n.isdecimal() for n in numbers):
                raise Refused("Choose between one and 20 proposals")
        elif numbers:
            raise Refused("Log out without choosing proposals")
        try:
            status = await self.backend.get("status")
        except (OSError, HTTPClientError, ValueError):
            status = {}  # a login must be possible while QueueServer is down
        waiting = status.get("queue_autostart_enabled") and status.get("items_in_queue")
        if status.get("running_item_uid") or status.get("manager_state") not in (None, "idle") or waiting \
                or (await self.beamline_state(max_age=0)).get("scan"):
            raise Refused("A scan is running or about to start. Wait until the queue and bsui are idle")
        if numbers:
            special = {p["id"] for p in (await self.login.choices())["commissioning"]}
            if len(numbers) > 1 and special & set(numbers):
                raise Refused("A commissioning proposal can only be logged in alone")
            if self.access:
                for session, answer in (await self.access.check(["pass-" + n for n in numbers])).items():
                    if answer["exists"] is False or answer.get("elsewhere"):
                        raise Refused(f"{session} {answer['reason']}")
        self.login.start(numbers)
        return self.login.state

    async def refuse_closed(self, sessions):
        """Ask before queueing what the worker's switch would ask in the middle of the night."""
        answers = await self.access.check(sessions, fresh=True) if self.access else {}
        for session, answer in answers.items():
            if not answer["ok"]:
                raise Refused(f"{session} {answer['reason']}, so nothing was sent")

    async def check_proposals(self, ids, switching=True):
        """The proposal each sample needs, or a refusal: data goes to the active one, whatever the sample says."""
        own = await asyncio.to_thread(self.samples().proposals, ids)
        if not any(p for _, p in own.values()):
            return {}, None
        active = await self.proposal()
        others = [(name, p) for name, p in own.values() if p and p != active]
        can_switch = switching and (self.backend.controls.caps or await self.backend.controls.discover()).get("switches")
        if others and not can_switch:
            name, belongs = others[0]
            raise Refused(f"“{name}” belongs to {belongs}, but new data goes to {active or 'an unknown proposal'}. "
                          "Switch the proposal first, or measure these samples separately")
        if others:
            loose = next((name for name, p in own.values() if not p), None)
            if loose:
                raise Refused(f"“{loose}” has no proposal, and this batch switches between proposals. Edit it to add one")
            await self.refuse_closed(sorted({p for _, p in own.values()}))
        return {i: p for i, (_, p) in own.items() if p} if can_switch else {}, active

    async def refuse_direct_beam(self):
        if reason := await self.exchange_blocker():
            raise Refused(reason)
        try:
            held = await asyncio.to_thread(direct_beam, self.store, True)
        except Exception:
            raise Refused("Redis does not answer, so it is not known whether the fast shutter is held open. Try again, or ask staff") from None
        if held:
            raise Refused("The fast shutter is held open by hand. Close it first")

    async def goto(self, spec, cap):
        """Go to one sample, after switching to its proposal so that its data lands there."""
        await self.refuse_direct_beam()
        ctrl = self.backend.controls
        args = [spec.holder_id, spec.sample_id, spec.updated, cap]
        own = await asyncio.to_thread(self.samples().proposals, [spec.sample_id])
        belongs = next((p for _, p in own.values() if p), None)
        if belongs and self.controls and belongs != (await self.beamline_state(max_age=0)).get("proposal"):
            blocker = await ctrl.motion_blocker(await self.backend.read("status"))
            if blocker:
                raise Refused(blocker)
            await self.refuse_closed([belongs])
            if (await ctrl.discover()).get("switches"):
                args.append(belongs)
            else:
                await self.controls.proposal({"number": belongs})
            self.beamline_time = -math.inf
        return await ctrl.submit_named("load_sample", args, value="goto piezo XYZ")

    async def import_samples(self, body, proposal):
        """Import a list, with what the facility says about the proposals it names."""
        book = self.samples()
        if any(role.startswith(("piezo_", "stage_")) for role in body.get("roles") or {}):
            try:
                pose = await self.current_pose()
                body = dict(body, base=pose if all(pose.get(f"piezo_{a}") is not None for a in "xyz") else None, limits=await asyncio.to_thread(read_limits, self.get_camera()))
            except Exception:
                body = dict(body, base=None)
        else:
            body = {k: v for k, v in body.items() if k not in ("base", "limits")}
        check = await asyncio.to_thread(book.edit, dict(body, dry_run=True), proposal)
        named = [p for p in check["proposals"] if p and p != proposal]
        access = await self.access.check(named) if named and self.access else {}
        if body.get("dry_run", True):
            return dict(check, access=access)
        wrong = [p for p in named if access.get(p, {}).get("exists") is False and p not in body.get("skip", [])]
        if wrong:
            raise Refused(f"{wrong[0]} does not exist. Correct the list, or leave those samples out")
        return await asyncio.to_thread(book.edit, body, proposal)

    async def current_pose(self):
        return await asyncio.to_thread(read_pose, self.get_camera())

    async def pose_at(self, params):
        """The stage positions that put a clicked spot at the beam, or the present ones without a click.

        The on-axis picture gives X and Y, the one from above X and Z. The third is where the stage is now.
        """
        camera, top = self.get_camera(), params.get("camera") == "top"
        before = await asyncio.to_thread(read_pose, camera)
        shift = dict.fromkeys(("piezo_x", "piezo_y", "piezo_z"), 0)
        if "x" in params:
            click = await asyncio.to_thread((self.get_top() if top else camera).preview, "piezo", float(params["x"]), float(params["y"]),
                                            int(params["width"]), int(params["height"]))
            if click["units"] not in ("µm", "μm", "um"):
                raise ValueError("Saving samples requires the piezo calibration in micrometres")
            shift.update({"piezo_x": click["dx"], "piezo_z" if top else "piezo_y": click["dy"]})
        else:
            await asyncio.sleep(0.05)
        pose = await asyncio.to_thread(read_pose, camera)
        if any(pose.get("piezo_" + axis) is None for axis in "xyz"):
            raise ValueError("The piezo positions cannot be read, so nothing was saved")
        if any(k.startswith("stage_") and v is None for k, v in pose.items()):  # the stages are stacked: one alone means nothing
            raise ValueError("The coarse stage (Huber) positions cannot be read, so nothing was saved")
        if moved(before, pose):
            raise ValueError("The stage is still moving. Click again when it stops")
        fields = ("piezo_x", "piezo_y", "piezo_z", "piezo_th", "piezo_chi",
                  *("stage_" + axis for axis in ("x", "y", "z", "theta", "chi", "phi")))
        return {k: pose.get(k) if k not in shift else pose[k] + shift[k] for k in fields}

    async def get(self, resource, params):
        backend, ctrl = self.backend, self.backend.controls
        if resource == "linkam-trend":
            return [p[:3] for p in self.trend]
        if resource == "lakeshore-trend":
            return [(p[0], *p[3:]) for p in self.trend]
        if resource in ("alignment-setup", "alignment-result"):
            return await alignment.read(self, resource)
        if resource == "exchanger-state":
            return await exchanger.state(self)
        if resource == "handover-state":
            return await going_home.state(self)
        if resource in ("setup-state", "setup-image"):
            return await beam_setup.read(self, resource, params)
        if resource == "note-state":
            return await self.notes.state()
        if resource == "login-choices":
            return await self.login.choices()
        if resource == "login-proposal":
            return await self.login.details(params["number"])
        if resource == "login-status":
            user, named, active = await asyncio.to_thread(
                login_records, self.store, "username", "data_sessions_authorized", "data_session")
            return dict(self.login.state, user=user, named=named, active=active)
        if resource == "beamline-status":
            return await self.beamline_state()
        if resource == "detail":
            camera = self.get_top() if params["camera"] == "top" else self.get_camera()
            region = [int(params[k]) for k in ("x", "y", "width", "height")]
            data = await asyncio.to_thread(jpeg, camera, region)
            if not data:
                raise HTTPException(503, "Waiting for a fresh camera frame.")
            return Response(data, media_type="image/jpeg", headers={"Cache-Control": "no-store"})
        if resource == "top-status":
            return dict(await asyncio.to_thread(self.get_top().status), calibration=self.calibrator.state)
        if resource == "top-frame":
            async with self.top_lock:
                if time.monotonic() - self.top_time >= 0.25:
                    self.top_frame = await asyncio.to_thread(jpeg, self.get_top())
                    self.top_time = time.monotonic()
                if not self.top_frame:
                    raise HTTPException(503, "Waiting for a fresh top-down frame.")
                return Response(
                    self.top_frame, media_type="image/jpeg", headers={"Cache-Control": "no-store"}
                )
        if resource == "microscope-status":
            async with self.telemetry_lock:
                if time.monotonic() - self.telemetry_time >= 1:
                    self.telemetry = await asyncio.to_thread(microscope_status, self.get_camera())
                    self.telemetry_time = time.monotonic()
                return self.telemetry
        if resource == "state":
            async with self.state_lock:
                if time.monotonic() - self.state_time >= self.state_interval:
                    await backend.refresh()
                    self.state_interval = (
                        min(30.0, self.state_interval * 2) if backend.state["errors"] else 0.8
                    )
                    if self.camera is not None and time.monotonic() - self.frame_time < 5:
                        try:
                            self.exposure = await asyncio.to_thread(self.camera.exposure_readback)
                            if not math.isfinite(self.exposure):
                                self.exposure = None
                            self.exposure_time = time.monotonic()
                        except (TimeoutError, RuntimeError, TypeError, ValueError):
                            self.exposure = None
                    self.state_time = time.monotonic()
                rbv = self.exposure if time.monotonic() - self.exposure_time < 4 else None
                self.name_samples()
                catalogue = getattr(self.bookmarks, "catalogue", None)
                reply = dict(
                    backend.state,
                    other_bar=self.other_bar(backend.state["queue"], dict(
                        mounted=catalogue["mounted"], names={h["id"]: h["name"] for h in catalogue["holders"]})) if catalogue else "",
                    capabilities=ctrl.caps,
                    command=ctrl.command,
                    exposure_rbv=rbv,
                    confirmation=ctrl.exposure_confirmation(rbv, self.exposure_time),
                    click_move_enabled=self.review is not None,
                    bookmarks_enabled=bool(self.options.get("bookmarks")),
                    bookmark_goto_max_um=self.options.get("bookmark_goto_max_um"),
                    controls=self.controls.state if self.controls else None,
                    queue_enabled=bool(backend.queue_controls),
                    queue_message=backend.queue_controls.message if backend.queue_controls else "",
                )
                if why := await self.exchange_blocker():  # the stages belong to the exchanger: every page greys out what moves, for this reason
                    reply.update(idle=False, idle_blocker=why, exchanging=True)
                return reply
        if resource == "bar-photo":
            return await asyncio.to_thread(self.photos().info, params["holder_id"])
        if resource == "bar-photo-image":
            data, mime = await asyncio.to_thread(self.photos().image, params["holder_id"])
            return Response(data, media_type=mime, headers={"Cache-Control": "no-store"})
        if resource == "bookmarks":  # browsing is read-only; edits/recall still require opt-in
            reply = await asyncio.to_thread(self.samples().read, params.get("session"), int(params.get("number", 0)),
                                            params.get("fresh") == "1")
            return dict(reply, proposal=await self.proposal())
        if resource == "click-position":
            return await self.pose_at(params)
        if resource == "frame":
            async with self.frame_lock:
                if time.monotonic() - self.frame_time >= 0.08:
                    self.frame = await asyncio.to_thread(self.picture, self.get_camera())
                    self.frame_time = time.monotonic()
                if not self.frame:
                    raise HTTPException(503, "Waiting for a fresh camera frame.")
                return Response(
                    self.frame, media_type="image/jpeg",
                    headers={"Cache-Control": "no-store", "X-Pose": json.dumps(self.frame_pose)},
                )
        if resource in ("click-preview", "scan-center"):
            top = params.get("camera") == "top" and resource == "click-preview"
            camera = self.get_top() if top else self.get_camera()
            size = int(params["width"]), int(params["height"])
            result = await asyncio.to_thread(
                camera.preview, params["stack"], float(params["x"]), float(params["y"]), *size
            )
            if resource == "scan-center":
                if result["stack"] != "piezo" or result["units"] not in ("µm", "μm", "um"):
                    raise ValueError(
                        "Scan placement requires the piezo calibration in micrometres."
                    )
                x, y = await asyncio.to_thread(camera.read_xy)
                return {"xy": [x + result["dx"], y + result["dy"]]}
            review = self.top_review if top else self.review
            if review:
                await review.offer(camera, result, size)
            return result
        if resource == "piezo-xy" and self.review:
            return {"xy": await asyncio.to_thread(self.get_camera().read_xy)}
        raise HTTPException(404, "Acquire resource unavailable.")

    async def change_overlay(self, body):
        top = body["camera"] == "top"
        camera = self.get_top() if top else self.get_camera()
        numbers = (overlays.TOP_PATH, overlays.TOP_BEAM) if top else overlays.ON_AXIS
        prefix, n = camera.epics_cfg.camera_prefix, body["n"]
        if body.get("show"):
            if top:
                raise Refused("The top-down camera always shows both marks")
            await asyncio.to_thread(overlays.choose, prefix, n)
        else:
            # Scans record the counts in these regions, so they stay put while one runs.
            blocker = await self.backend.controls.motion_blocker(await self.backend.read("status"))
            if blocker:
                raise Refused(f"The beam mark cannot change now. {blocker}")
            change = {k: body[k] for k in ("move", "grow", "center") if k in body}
            await asyncio.to_thread(overlays.adjust, prefix, n, numbers, camera.config.ui.display_max_dim, **change)
        if self.review:
            self.review.current = self.top_review.current = None
        self.telemetry_time = -math.inf
        return {"message": "Beam mark updated"}

    async def doubts(self, ids, queued=False):
        """What to ask before measuring these samples. A position is both stages, and the worker goes back to both."""
        saved = await asyncio.to_thread(self.samples().saved_with, ids) if ids else []
        both = "move_stages" in (self.backend.controls.caps or await self.backend.controls.discover())["plans"]
        first = {}
        for name, stage, _ in saved:
            for axis, value in stage.items():
                other, at = first.setdefault(axis, (name, value))
                if not both and abs(value - at) > APART_MM:
                    raise Refused(f"“{other}” and “{name}” were saved at different places of the coarse stage (Huber), and this worker moves only the "
                                  "fine stage between samples. Ask staff to update the profile")
        asks, guessed = [], [name for name, _, maybe in saved if maybe]
        taken = sum(maybe == "taken" for _, _, maybe in saved)
        if self.store and (check := (await self.beamline_state(max_age=5)).get("beamstop_check")):
            asks.append(check["text"].rstrip("."))
        exchange = await self.exchange_view()
        if exchange.get("configured") and exchange["safe"].get("level") == "bad" and not exchange.get("exchange"):
            asks.append(exchange["safe"]["text"].rstrip("."))
        if ((getattr(self.bookmarks, "catalogue", None) or {}).get("homing") or {}).get("pending"):
            asks.append("The stage motors (SmarActs) were not homed after a bar was loaded by hand. Saved positions and alignments may be off")
        lone = [name for name, stage, _ in saved if not stage]
        if lone and first:
            asks.append(f"{', '.join(lone[:3])}{' and others' if len(lone) > 3 else ''} {'has' if len(lone) == 1 else 'have'} no saved position of the coarse stage (Huber), "
                        "so it stays where the sample before left it. Place them again")
        if first and not both:
            try:
                pose = await self.current_pose()
            except Exception:
                pose = {}
            moved = [axis for axis, (_, at) in first.items() if isinstance(pose.get(axis), (int, float)) and abs(pose[axis] - at) > APART_MM]
            if moved:
                asks.append("The coarse stage (Huber) has moved since these samples were saved, so the beam will not hit the saved places")
        if guessed and not queued:  # steps for the queue are asked about once, with the choices, when Start is pressed
            asks.append(f"{len(guessed)} of {len(saved)} positions were never looked at ({len(guessed) - taken} worked out, {taken} taken over from others). "
                        f"If the bar sits differently from the list, {'that film is' if len(guessed) == 1 else 'those films are'} missed")
        return asks

    async def count_look(self, by_go):
        """Somebody pressed Go (or Start) at the stop in front of a film: that film was looked at, and is \"seen\" from now on."""
        try:
            held = self.backend.state.get("running_item") or {}
            last = next(iter(self.backend.state.get("history") or []), None) or {}
            sample = last.get("sample_id")
            if last.get("name") not in night_check.LOADS or not sample or last.get("outcome") != "completed":
                return
            if not (held.get("waits") if by_go else sample in self.looks_asked):
                return
            self.looks_asked.discard(sample)
            book = self.samples()
            found = next((s for s in (await asyncio.to_thread(book.read))["samples"] if s["id"] == sample), None)
            if found and (found["md"].get("to_confirm") or found["md"].get("checked") == "taken"):
                await asyncio.to_thread(book.edit, dict(op="confirm", samples=[dict(sample_id=sample, updated=found["updated"])], how="seen"), await self.proposal())
        except Exception:
            pass  # a look that could not be written is a look that does not count: Start asks again

    async def refuse_shutter(self):
        """Before every Start the whole waiting queue is looked at once more: an exchange that the photon shutter could be open for, or scans behind a closed one, do not start."""
        if self.raw_batch is None:
            return
        await self.mend()
        waiting = (await self.backend.get("queue/get"))["items"]
        bad = [p["text"] for p in shutters.problems(waiting) if p["level"] == "stop"]
        if bad:
            raise Refused(f"{bad[0]}. Put the shutter steps right before you start")

    async def refuse_other_bar(self):
        """A queue that would stop at once, because its next samples are not on the stage, does not start."""
        if self.bookmarks is None:
            return
        waiting = (await self.backend.get("queue/get"))["items"]
        wrong = self.other_bar([dict(name=i.get("name"), holder_id=(i.get("args") or [None])[0]) for i in waiting], await asyncio.to_thread(self.samples().bars))
        if wrong:
            raise Refused(f"{wrong}. Put the right one there and choose it under “On the stage”, or remove those steps")

    @staticmethod
    def other_bar(items, holders):
        for item in items:
            if item.get("name") in ("queue_stop", "exchange_holder"):
                return ""
            if item.get("name") in ("load_sample", "align_sample", "align_samples"):
                holder = item["holder_id"]
                if holder == holders["mounted"]:
                    return ""
                return (f"The next samples are on {holders['names'].get(holder, 'a bar that is no longer listed')}. "
                        f"{holders['names'].get(holders['mounted'], 'No bar')} is on the stage")
        return ""

    async def as_now(self, steps):
        """Steps from the history with the present version of their samples."""
        if not self.options.get("bookmarks"):
            return steps
        return planner.follow(steps, await asyncio.to_thread(self.samples().present))[0]

    async def add_mended(self, body):
        """Add steps, and then see that every exchange in the queue still has its shutter steps."""
        reply = await self.raw_batch(body)
        await self.mend()
        return reply

    async def mend(self):
        """Every exchange gets the step that closes the photon shutter directly before it, and the one that opens it after it (shutters.py)."""
        if self.raw_batch is None or not self.backend.queue_controls:
            return []
        fixes = shutters.mend((await self.backend.get("queue/get"))["items"])
        for fix in fixes:
            await self.raw_batch({"items": [fix["item"]], "before_uid": fix["before"]})
        return fixes

    async def follow_samples(self):
        """Let waiting steps use the samples as they are now, and return how many scans changed.

        The worker refuses a step whose sample was edited after it was queued, and a scan with spots names places on the
        stage. After a bar was shifted, or a position confirmed, both would stop the queue in the middle of the night.
        """
        if self.bookmarks is None or self.add_batch is None or not self.backend.queue_controls:
            return 0
        waiting = (await self.backend.get("queue/get"))["items"]
        if not any(i.get("name") in ("load_sample", "align_sample", "align_samples", "acquire_from_spec") for i in waiting):
            return 0
        now = await asyncio.to_thread(self.samples().present)
        fresh, first, scans = planner.follow(waiting, now)
        if first is None:
            return 0
        # Added before the old ones go, so that nothing is lost if the connection breaks in between.
        await self.add_batch({"items": fresh[first:], "pos": "back"})
        await self.backend.queue_controls.post("queue/item/remove/batch", {"uids": [i["item_uid"] for i in waiting[first:]]})
        return scans

    async def enqueue(self, items):
        """Add to the back, but before a last step that closes the photon shutter, unless these open it themselves."""
        place = {"pos": "back"}
        if not any(i["name"] == "shopen" for i in items):
            try:
                waiting = (await self.backend.get("queue/get"))["items"]
            except Exception:
                waiting = []
            # Only tidying up may follow that step: back to the energy, the heater off.
            for item in reversed(waiting):
                if item.get("name") == "shclose":
                    place = {"before_uid": item["item_uid"]}
                if item.get("name") not in ("mv", "linkam_off", "lakeshore_off", "move_stages"):
                    break
        await self.add_batch({"items": items, **place})

    async def leftover_energy(self, energy):
        """The energy at which the queue will have ended, if that is not the present one."""
        try:
            waiting = (await self.backend.get("queue/get"))["items"]
        except Exception:
            return None
        ends = [i["args"][1] for i in waiting if i.get("name") == "mv" and (i.get("args") or [None])[0] == "energy"]
        return ends[-1] if ends and energy is not None and abs(ends[-1] - energy) > 1 else None

    async def measure(self, body):
        """Check a batch of measurements, and add it as one piece when asked to."""
        draft = planner.Measurement.model_validate(body["draft"])
        cap = self.options.get("bookmark_goto_max_um")
        if draft.samples and not (self.options.get("bookmarks") and cap):
            raise Refused("Moving to bookmarks was not enabled at launch")
        caps = await self.backend.controls.discover()
        proposals, active = await self.check_proposals([s.id for s in draft.samples]) if draft.samples else ({}, None)
        now = await self.beamline_state(max_age=0) if self.store else {}
        energy = now.get("energy")
        if draft.energy:
            for value in (min(draft.energy.boundaries), max(draft.energy.boundaries)):
                check_setpoint("energy", value, energy)
        home, phi = None, None
        if not caps["fresh_spots"] and (draft.spots or (draft.energy and (draft.arc or draft.rotation))):
            raise Refused("New spots and combined energy scans need a newer smi-plans in the worker. Ask beamline staff")
        if not draft.samples and (draft.spots or draft.pattern):
            home = await asyncio.to_thread(self.get_camera().read_xy)
        if draft.rotation:
            phi = (await self.current_pose()).get("stage_phi")
            low, high = (await asyncio.to_thread(read_limits, self.get_camera())).get("stage_phi", (-math.inf, math.inf))
            if not all(low <= a <= high for a in draft.rotation.angles()):
                raise Refused(f"The stage can only rotate from {low:g} to {high:g}°")
        aligned = await asyncio.to_thread(self.samples().aligned) if draft.incidence and draft.samples else set()
        if draft.incidence and not draft.align:
            asks_angle = [s.name for s in draft.samples if s.id not in aligned]
        if draft.temperatures and not isinstance((now.get(draft.heater) or {}).get("temperature"), (int, float)):
            raise Refused(f"The heating stage ({draft.heater.capitalize()}) reports no temperature, so it is not connected")
        if (draft.exposures or draft.name_parts is not None) and not caps.get("exposures"):
            raise Refused("File names of your own and an exposure for each angle need a newer smi-plans in the worker. Ask beamline staff")
        try:
            limits = await asyncio.to_thread(read_limits, self.get_camera())
        except Exception:
            limits = {}  # the worker checks them again before it moves
        used = {}
        if draft.spots and draft.samples:
            past = [i for i in (await self.backend.get("history/get"))["items"] if (i.get("result") or {}).get("exit_status") != "failed"]
            waiting = await self.backend.get("queue/get")
            used = planner.used_places([*past, *waiting["items"], *([waiting["running_item"]] if waiting.get("running_item") else [])])
        holders = await asyncio.to_thread(self.samples().bars) if draft.samples else dict(mounted=None, names={})
        if draft.samples and (gone := await asyncio.to_thread(self.samples().fallen, [s.id for s in draft.samples])):
            raise Refused(f"{', '.join(gone[:4])}{f' and {len(gone) - 4} more' if len(gone) > 4 else ''} fell off {'its bar' if len(gone) == 1 else 'their bars'}. Leave {'it' if len(gone) == 1 else 'them'} out")
        # What waits in the queue ends on some bar: the new batch starts from that one, not from the one on the stage now.
        try:
            queued_end = night.last_bar((await self.backend.get("queue/get"))["items"]) if draft.samples else None
        except Exception:
            queued_end = None
        plan = await asyncio.to_thread(partial(
            planner.measure_bars, draft, cap, proposals, active, mounted=queued_end if queued_end in holders["names"] else holders["mounted"], bars=holders["names"],
            exchange="exchange_holder" in caps["plans"], places=holders.get("places"), waitable="wait_for_go" in caps["plans"], waits=caps.get("wait_timeout", ""), energy_now=energy, home=home, aligned=aligned, phi_now=phi, limits=limits, used=used, batch="align_samples" in caps["plans"]))
        missing = {i["name"] for i in plan["items"] if i["item_type"] == "plan"} - set(caps["plans"])
        if missing:
            raise Refused(f"The worker does not offer {', '.join(sorted(missing))}")
        items = plan.pop("items")
        chamber = (now.get("chamber") or {}).get("state")
        if chamber not in ("pumped", "unknown", None):
            plan["warnings"].insert(0, f"The sample chamber is not ready for scans ({chamber}). Pump it on the Environment page first.")
        if now.get("ring_current") is not None and now["ring_current"] < 1:
            plan["warnings"].insert(0, "There is no beam in the ring now." + (" The first scan waits for it by itself." if now.get("waits_for_beam") else ""))
        plan["ask"] = await self.doubts([s.id for s in draft.samples], queued=True)
        if draft.incidence and not draft.align and asks_angle:
            plan["ask"].append(f"{', '.join(asks_angle[:4])}{f' and {len(asks_angle) - 4} more' if len(asks_angle) > 4 else ''} "
                               f"{'was' if len(asks_angle) == 1 else 'were'} never aligned, so the incidence angles may be wrong")
        plan["warnings"][:0] = [f"{a}." for a in plan["ask"]]
        ends = None if draft.energy else await self.leftover_energy(energy)
        if ends:
            plan["warnings"].insert(0, f"What already waits in the queue ends at {ends:g} eV, so this is measured at that energy, not at the present {energy:g} eV.")
        if body.get("submit") is not True:
            return plan
        status = await self.backend.read("status")
        if len(items) > 1 and (status.get("plan_queue_mode") or {}).get("ignore_failures") is not False:
            raise Refused("The queue must stop when a scan fails. Ask staff to change its mode")
        if self.add_batch is None:
            raise Refused("Adding to the queue was not enabled at launch")
        await self.enqueue(items)
        runs = plan["runs"]
        if body.get("start") is True and not status.get("items_in_queue") and self.backend.queue_controls:
            await self.refuse_direct_beam()
            now = await self.backend.read("status")
            if now.get("items_in_queue") == len(items):  # only what was just checked and added
                await self.backend.queue_controls.run("start", now.get("plan_queue_uid"))
                return dict(message=f"Started: {runs} {'scan' if runs == 1 else 'scans'}.")
        waiting = "They start by themselves." if status.get("queue_autostart_enabled") else "Now press Start in the queue bar at the top."
        return dict(message=f"Added {runs} {'scan' if runs == 1 else 'scans'}. {waiting}")

    async def set_detector_exposure(self, seconds):
        """Set it as a plan of its own and wait for it, because an immediate command is one plan."""
        ctrl = self.backend.controls
        command = await ctrl.submit_named("det_exposure_time", [seconds, seconds], value=seconds)
        for _ in range(40):
            if not ctrl.pending:
                break
            await asyncio.sleep(0.5)
        command = ctrl.command or command
        if command.get("state") == "rejected" or command.get("outcome") not in (None, "completed") or ctrl.pending:
            raise Refused(f"The detector exposure was not set: {command.get('message') or command.get('outcome') or 'no answer in 20 s'}")

    async def quick_scan(self, body):
        """Run one quick scan at once when nothing else runs, or add quick scans to the queue."""
        draft, now, ctrl = planner.Quick.model_validate(body["scan"]), body.get("now") is True, self.backend.controls
        cap, proposals, home = self.options.get("bookmark_goto_max_um"), {}, None
        if draft.where == "samples":
            if now:
                raise Refused("Scans of listed samples go through the queue")
            if not (self.options.get("bookmarks") and cap):
                raise Refused("Going to samples was not enabled at launch")
            proposals, _ = await self.check_proposals([s.id for s in draft.samples])
            asks = await self.doubts([s.id for s in draft.samples])
            if asks and body.get("confirmed") is not True:
                return dict(ask=asks)
        elif draft.where == "spot" and not now:
            home = await asyncio.to_thread(self.get_camera().read_xy)
        if draft.tag:  # its data would go to the active proposal
            await self.check_proposals([draft.tag.id], switching=False)
        items = planner.quick(draft, cap, proposals, home, now)
        missing = {i["name"] for i in items} - set((await ctrl.discover())["plans"])
        if missing:
            raise Refused(f"The worker does not offer {', '.join(sorted(missing))}")
        if now:
            await self.refuse_direct_beam()
            if len(items) != 1:
                raise Refused("An image at another spot goes through the queue")
            blocker = idle_blocker(await self.backend.read("status"))
            if blocker:
                raise Refused(blocker)
            if draft.exposure:
                await self.set_detector_exposure(draft.exposure)
            return dict(await ctrl.submit_named(items[0]["name"], items[0]["args"], kwargs=items[0]["kwargs"], value=draft.name or draft.kind))
        status = await self.backend.read("status")
        if len(items) > 1 and (status.get("plan_queue_mode") or {}).get("ignore_failures") is not False:
            raise Refused("The queue must stop when a scan fails. Ask staff to change its mode")
        if self.add_batch is None:
            raise Refused("Adding to the queue was not enabled at launch")
        await self.enqueue(items)
        n = max(1, len(draft.samples))
        waiting = "It starts by itself." if status.get("queue_autostart_enabled") else "Now press Start in the queue bar at the top."
        return dict(message=f"Added {n} quick {'scan' if n == 1 else 'scans'}. {waiting}")

    async def repeat(self, body):
        """The same measurement again, at the present position of its sample in the list."""
        items = (await self.backend.get("history/get"))["items"]
        old = next((i for i in items if i.get("item_uid") == body["uid"]), None)
        if not old or old.get("name") != "acquire_from_spec":
            raise Refused("This one cannot be repeated from here. Set it up again")
        item, cap = {k: old[k] for k in ("item_type", "name", "args", "kwargs") if k in old}, self.options.get("bookmark_goto_max_um")
        spec = item["args"][0]
        sample, added = (spec.get("md") or {}).get("sample_id"), [item]
        if sample:
            found = await asyncio.to_thread(self.samples().whereabouts, sample)
            if not found:
                raise Refused("The sample is no longer in the list, not on the stage, or has no position")
            proposals, _ = await self.check_proposals([sample])
            asks = await self.doubts([sample])
            if asks and body.get("confirmed") is not True:
                return dict(ask=asks)
            for part in [*(spec.get("axes") or []), spec.get("spots") or {}]:
                if "center" in part:  # a pattern lists places on the stage, new spots only their distance from the centre
                    if part.get("type") == "spatial":
                        for k, axis in enumerate("xy"):
                            part.update({axis: [v - part["center"][k] + found["at"][k] for v in part[axis]]} if axis in part else {})
                    part["center"] = found["at"]
            own = proposals.get(sample)
            go, last = [found["holder_id"], sample, found["updated"], cap], found.get("aligned") or {}
            if spec.get("if_aligned") and not last.get("ok"):  # it would be left out again
                added.insert(0, dict(item_type="plan", name="align_sample", args=[
                    *go, last.get("routine") or "alignment_gisaxs", last.get("angle") or 0.15, own or "", True, not any(a.get("name") == "arc" for a in spec.get("axes") or [])]))
            else:
                added.insert(0, dict(item_type="plan", name="load_sample", args=[*go, *([own] if own else [])]))
        status = await self.backend.read("status")
        if (status.get("plan_queue_mode") or {}).get("ignore_failures") is not False:
            raise Refused("The queue must stop when a scan fails. Ask staff to change its mode")
        if body.get("front"):  # a film that Stop now cut: it goes before the others, so that the order of the night is kept
            await self.add_batch({"items": added, "pos": "front"})
        else:
            await self.enqueue(added)
        return dict(message=f"{spec.get('name') or 'The measurement'} is in the queue again." + ("" if sample else " It measures where the stage is then."))

    async def move_stage(self, targets, name):
        """Both stages together to these positions, {axis: value} as the motors show them."""
        if not targets:
            raise Refused("The stage is there already")
        return await self.backend.controls.submit_named("move_stages", [targets], value=name)

    async def go_back(self, body):
        """Back to a position the stage was at: only the axes that differ now, by more than the readback flickers."""
        pose = body["pose"]
        now = await asyncio.to_thread(read_pose, self.get_camera())
        axes = {k: (1.0 if k.startswith("piezo") else 0.001) for k in ("piezo_x", "piezo_y", "piezo_z", "stage_x", "stage_y", "stage_z")}
        targets = {k: pose[k] for k, tolerance in axes.items()
                   if isinstance(pose.get(k), (int, float)) and math.isfinite(pose[k]) and now.get(k) is not None and abs(pose[k] - now[k]) > tolerance}
        return await self.move_stage(targets, "an earlier position")

    async def fill_bar(self, body):
        """Positions for the rest of the bar from two placed samples; saved as to be confirmed, or the stage steps to the next one."""
        if not self.options.get("bookmarks"):
            raise Refused("Samples cannot be changed: Finch was started without --bookmarks")
        spacing, slot = body.get("spacing") or {}, body.get("slot")  # "" means the names, None the order
        if not isinstance(spacing, dict) or not (slot is None or isinstance(slot, str)):
            raise ValueError("Invalid spacing or column")
        try:
            limits = await asyncio.to_thread(read_limits, self.get_camera())
        except Exception:
            limits = {}  # not readable now: the plan says that the limits are not known
        book, submit = self.samples(), body.get("submit") is True and not body.get("next")
        reply = await asyncio.to_thread(book.fill_bar, body["holder_id"], limits, spacing, slot, submit)
        if not body.get("next"):
            return reply
        row = next((r for r in reply["rows"] if r["id"] == reply["next"]), None)
        if row is None or not row["ok"]:
            raise Refused(f'{row["name"]}: {row["why"] or "no position can be worked out"}' if row else "Every sample of this holder has a position")
        command = await self.move_stage(row["pose"], row["name"])
        return dict(command=command, name=row["name"], catalogue=reply["catalogue"])

    async def many_bars(self, body):
        """Spread a list over bars, turn a bar round, a sample that fell off, bars into places. A spread needs the travel of the stages."""
        if not self.options.get("bookmarks"):
            raise Refused("Samples cannot be changed: Finch was started without --bookmarks")
        body = {k: v for k, v in body.items() if k not in ("base", "limits")}
        if body.get("op") == "spread":
            try:
                limits = await asyncio.to_thread(read_limits, self.get_camera())
            except Exception:
                limits = {}  # the plan says that the travel is not known
            pose = {}
            if body.get("first") is not None or body.get("first_now"):
                try:
                    pose = await self.current_pose()
                except Exception:
                    pose = {}
            if body.pop("first_now", False):  # where the stage is now is where the first sample is
                if pose.get(body.get("axis", "stage_x")) is None:
                    raise Refused("The position of the stages cannot be read now")
                body["first"] = pose[body.get("axis", "stage_x")]
            body = dict(body, limits=limits, base=pose if all(pose.get(f"piezo_{a}") is not None for a in "xyz") else None)
        proposal = await self.proposal()
        reply = await asyncio.to_thread(bars_many.edit, self.samples(), body, proposal)
        reply["catalogue"] = dict(reply["catalogue"], proposal=proposal)
        if body.get("op") == "reverse" or (body.get("op") == "spread" and body.get("dry_run") is False):
            try:
                reply["followed"] = await self.follow_samples()
            except Exception as exc:
                reply["followed_problem"] = f"The waiting scans could not be updated: {exc}"
        return reply

    async def bar_photo(self, body):
        """The photo of a bar and the marks on it; with two clicks on the camera, the positions that follow from them."""
        try:
            return await self.bar_photo_op(body)
        except ValidationError as exc:
            raise ValueError(bar_photo.plain(exc)) from None

    async def bar_photo_op(self, body):
        if not self.options.get("bookmarks"):
            raise Refused("Samples cannot be changed: Finch was started without --bookmarks")
        photos, op, holder = self.photos(), body.get("op"), body.get("holder_id")
        if op == "solve":
            return bar_photo.solve(bar_photo.Marks.model_validate(body["marks"]))
        if not isinstance(holder, str) or not holder.replace("-", "").replace("_", "").isalnum() or len(holder) > 128:
            raise ValueError("Choose a bar")
        if op == "image":
            return await asyncio.to_thread(photos.put_image, holder, body["data"])
        if op == "marks":
            return await asyncio.to_thread(photos.put_marks, holder, bar_photo.Marks.model_validate(body["marks"]))
        if op == "remove":
            return await asyncio.to_thread(photos.remove, holder)
        info = await asyncio.to_thread(photos.info, holder)
        if "l" not in (info["found"] or {}):
            info["found"] = None  # kept by the first version, which named the corners otherwise
        if not info["marks"]:
            raise Refused("Click the two corners of the bar on its photo first")
        marks, camera = bar_photo.Marks.model_validate(info["marks"]), bar_photo.Camera.model_validate(body["camera"])
        try:
            limits = await asyncio.to_thread(read_limits, self.get_camera())
        except Exception:
            limits = {}  # the plan says that they are not known
        if op == "near":
            return bar_photo.near(body["which"], marks, camera, limits, body.get("first"), info["found"])
        if op not in ("plan", "fill"):
            raise ValueError("Unknown action")
        flip = body.get("flip")
        flip = bool((info["found"] or {}).get("flip")) if flip is None else flip is True
        looked = [x for x in (body.get("looked") or [])[:5] if isinstance(x, dict) and x.get("answer") in ("yes", "click", "other")]
        found = bar_photo.plan(marks, body["p_pose"], body["q_pose"], camera, limits, flip, looked, info["found"])
        book = self.samples()
        catalogue = await asyncio.to_thread(book.read)
        mine = [s for s in catalogue["samples"] if s["holder_id"] == holder and s["md"].get("from_photo")]
        names = {r["name"].casefold() for r in found["rows"] if r["ok"]}
        found["renews"] = sorted(s["name"] for s in mine if s["name"].casefold() in names)
        found["leftover"] = sorted(s["name"] for s in mine if s["name"].casefold() not in names)
        if op == "plan":
            return found
        if not found["ok"]:
            raise Refused(found["problems"][0])
        rows = [dict(name=r["name"], pose=r["pose"]) for r in found["rows"] if r["ok"]]
        if not rows:
            raise Refused("None of the places can be reached by the stages")
        proposal = await self.proposal()
        looks = {x.get("id") for x in looked if x["answer"] in ("yes", "click")}
        seen = [r["name"] for r in found["rows"] if r["ok"] and r["id"] in looks]  # what was looked at counts as seen from now on
        reply = await asyncio.to_thread(book.edit, dict(op="photo_fill", holder_id=holder, rows=rows, seen=seen, overwrite=body.get("overwrite") is True), proposal)
        reply["catalogue"] = dict(reply["catalogue"], proposal=proposal)
        await asyncio.to_thread(photos.put_found, holder, found["left"], found["right"], found["flip"])
        try:
            reply["followed"] = await self.follow_samples()
        except Exception as exc:
            reply["followed_problem"] = f"The waiting scans could not be updated: {exc}"
        return dict(reply, unreachable=[r["name"] for r in found["rows"] if not r["ok"]], leftover=found["leftover"], checked=found["checked"], accuracy=found["accuracy"]["text"])

    async def post(self, resource, body):
        backend, ctrl = self.backend, self.backend.controls
        if resource == "bar-photo":
            return await self.bar_photo(body)
        if resource == "measure":
            return await self.measure(body)
        if resource == "quick-scan":
            return await self.quick_scan(body)
        if resource == "alignment-scan":
            return await alignment.scan(self, body)
        if resource == "alignment-move":
            return await alignment.move(self, body)
        if resource == "exchanger":
            try:
                return await exchanger.act(self, body)
            finally:
                self.beamline_time = -math.inf
        if resource == "setup":
            try:
                return await beam_setup.act(self, body)
            finally:
                self.beamline_time = -math.inf
        if resource == "queue-repeat":
            return await self.repeat(body)
        if resource == "go-back":
            return await self.go_back(body)
        if resource == "fill-bar":
            return await self.fill_bar(body)
        if resource == "bars-many":
            return await self.many_bars(body)
        if resource == "going-home":
            return await going_home.act(self, body)
        if resource == "night-check":
            action = body.get("action", "summary")
            if action not in ("summary", "tour", "stops", "bar_now", "check", "waits", "release") or not self.backend.queue_controls or self.add_batch is None:
                raise Refused("Looking at the queue before it starts is not available here")
            seconds = body.get("seconds") or 0
            if not isinstance(seconds, int) or not 0 <= seconds <= 86400:
                raise Refused("The time must be between 0 and 24 hours")
            return await {"summary": lambda: night_check.summary(self), "tour": lambda: night_check.tour(self, body.get("expected")),
                          "stops": lambda: night_check.stops(self, body.get("expected"), seconds),
                          "bar_now": lambda: night_check.bar_now(self, body.get("expected"), body.get("uids") or []),
                          "check": lambda: night_check.check(self), "waits": lambda: night_check.waits(self),
                          "release": lambda: night_check.release(self, body.get("expected"), body.get("how"), seconds or 600)}[action]()
        if resource == "login":
            return await self.change_login(body)
        if resource == "note":
            return await self.notes.send(body)
        if resource == "queue-edit" and backend.queue_controls:
            return {"message": await backend.queue_controls.edit(
                body["action"], body["uids"], body["expected"], body.get("before"), body.get("after"))}
        if resource == "queue-action" and backend.queue_controls:
            if body["action"] in ("start", "resume", "reload"):
                await self.refuse_direct_beam()
            if body["action"] in ("pause-deferred", "pause-immediate", "stop-plan", "abort-plan") and (await self.exchange_view()).get("exchange") \
                    and not (await self.exchange_view())["exchange"]["stopped"]:
                raise Refused("The sample exchanger is moving. Pause and Stop of the queue do not act on the arm: Hold or Stop the exchanger with the buttons at the top of the page")
            expected = body["expected"]
            if body["action"] == "start":
                await self.refuse_other_bar()
                await self.refuse_shutter()
                await self.count_look(False)
                if (await backend.read("status")).get("plan_queue_uid") == expected and await self.follow_samples():
                    expected = (await backend.read("status")).get("plan_queue_uid")  # the same steps, with the present positions
            return {"message": await backend.queue_controls.run(body["action"], expected, body.get("shutter"))}
        if resource == "click-move" and self.review:
            if set(body) - {"camera"} != {"move_id"}:
                raise ValueError("Submit only the current preview ID")
            if self.calibrator.running:
                raise Refused("Wait for the camera calibration to finish")
            if body.get("camera") == "top":
                return await self.top_review.commit(self.get_top(), ctrl, body["move_id"])
            return await self.review.commit(self.get_camera(), ctrl, body["move_id"])
        if resource == "bookmark" and self.options.get("bookmarks"):
            if body.get("op") == "goto":
                spec = Recall.model_validate({k: v for k, v in body.items() if k != "op"})
                cap = self.options.get("bookmark_goto_max_um")
                if not cap:
                    raise Refused("Bookmark motion was not enabled at launch")
                return await self.goto(spec, cap)
            proposal = await self.proposal()
            reply = await (self.import_samples(body, proposal) if body.get("op") == "import"
                           else asyncio.to_thread(self.samples().edit, body, proposal))
            reply["catalogue"] = dict(reply["catalogue"], proposal=proposal)
            if body.get("op") in ("place", "shift", "position", "confirm", "edit", "swap", "import") and not body.get("dry_run"):
                try:
                    reply["followed"] = await self.follow_samples()
                except Exception as exc:  # the edit itself is done; Start tries again
                    reply["followed_problem"] = f"The waiting scans could not be updated: {exc}"
            return reply
        if resource == "sample-sheet":
            data = b64decode(body["data"]) if "data" in body else body["text"].encode()
            return await asyncio.to_thread(parse, data, body.get("sheet"))
        if resource == "overlay":
            return await self.change_overlay(body)
        if resource == "top-exposure":
            rbv = await asyncio.to_thread(self.get_top().exposure_readback)
            return await ctrl.submit(resource, body["value"], exposure_rbv=rbv)
        if self.controls and resource == "direct-beam":
            if body.get("action") == "leave":  # staff tools are being hidden
                try:
                    if not await asyncio.to_thread(direct_beam, self.store, True):
                        return {"message": ""}
                except Exception:
                    pass  # not known, so close it
                body = {"action": "close"}
            try:
                return await self.controls.direct_beam(body)
            finally:
                self.beamline_time = -math.inf
        if resource == "heater-use":
            if body.get("heater") not in HEATERS_USED or type(body.get("use")) is not bool:
                raise Refused("Unknown heating stage")
            await asyncio.to_thread(use_heater, self.store, body["heater"], body["use"])
            self.beamline_time = -math.inf
            return dict(message="Changed")
        if self.controls and resource in ("shutter", "chamber", "linkam", "lakeshore", "go", "project", "proposal"):
            if resource == "chamber" and body.get("action") == "start_waxs":
                now = await self.beamline_state(max_age=0)
                if (now.get("chamber") or {}).get("state") != "pumped":
                    raise Refused("The WAXS detector can only be started while the chamber is pumped")
            if resource == "go":
                await self.count_look(True)
            return await getattr(self.controls, resource)(body)
        if resource == "calibrate":
            if body.get("stop"):
                self.calibrator.stop = True
                return self.calibrator.state
            await self.calibrator.start(
                body["stack"], float(body["x"]), float(body["y"]), (int(body["width"]), int(body["height"])), body["step"])
            return self.calibrator.state
        if resource == "shot":
            if body.get("sample"):
                await self.check_proposals([body["sample"]["id"]], switching=False)
            return await ctrl.submit_shot(body["detectors"], body.get("sample"))
        if resource == "position":
            device = body["device"]
            scope = await asyncio.to_thread(microscope_status, self.get_camera())
            current = scope["pose"].get(pose_key(device))
            return await ctrl.submit_position(device, body["value"], current)
        if resource == "setpoint":
            device = body["device"]
            current = (await self.beamline_state(max_age=0)).get(SETPOINTS.get(device))
            return await ctrl.submit_setpoint(device, body["value"], current)
        if resource in ("jog", "exposure"):
            rbv = self.exposure if time.monotonic() - self.exposure_time < 4 else None
            return await ctrl.submit(
                resource, body["value"], jog_device=body.get("device"), exposure_rbv=rbv
            )
        raise HTTPException(405, "Acquire action not enabled.")


def acquire_error(exc):
    if isinstance(exc, ValidationError):
        where = ".".join(map(str, exc.errors()[0]["loc"]))
        return HTTPException(400, f"{where}: {exc.errors()[0]['msg']}")
    if isinstance(exc, (Refused, Rejected, ValueError)):
        return HTTPException(409, str(exc)[:500])
    if isinstance(exc, (KeyError, TypeError, OverflowError)):
        return HTTPException(400, "Invalid or missing Acquire parameter.")
    if isinstance(exc, HTTPClientError):
        return HTTPException(
            503, f"QueueServer HTTP {exc.code}; check the worker and queue history."
        )
    return HTTPException(
        503, "Acquisition resource unavailable; check configuration, readbacks and queue history."
    )
