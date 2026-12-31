"""Two workstation commands. Device bindings and maximum jog come from the launcher."""

import asyncio
import math
import re
import time
from uuid import uuid4

from pydantic import ValidationError

from .planner import Place


# Defaults are in installed motor coordinates. The profile has chi, not piezo phi.
PIEZO_DEFAULTS = {
    "sample_piezo_x": (500.0, "um"),
    "sample_piezo_y": (500.0, "um"),
    "sample_piezo_z": (500.0, "um"),
    "sample_piezo_th": (0.1, "deg"),
    "sample_piezo_chi": (0.1, "deg"),
}


# Coordinated beamline settings, with the readback that shows them.
SETPOINTS = {"waxs": "waxs_arc", "energy": "energy", "attenuation": "attenuation"}
# Largest jog. Typed positions have no such limit: only the motor's own limits apply.
JOG_LIMITS = {"um": 10000, "mm": 10, "deg": 1}
MIRROR_CHANGE_EV = 4000
WAXS_BLOCKED_DEG = (10, 14)
# The worker's name for the exposure of the camera above the sample.
TOP_EXPOSURE = "oav2_acquire_time"
SHOTS = {"saxs": ["pil2M"], "waxs": ["pil900KW"], "both": ["pil2M", "pil900KW"], "cameras": None}
BACKGROUND_TASKS = "Worker has background tasks"


def reason(result):
    """Why a plan failed. Bluesky names only the device whose status failed; what went wrong is further up in its traceback."""
    message = result.get("msg") or ""
    if re.search(r"FAILED \S+:Acquire\b", message + (result.get("traceback") or "")):
        return "The detector did not start its exposure. Is it switched on? The WAXS detector is off while the chamber is not pumped, and has to be started afterwards"
    if "Status(" in message:
        causes = re.findall(r"^(?:[\w.]*\.)?(?!FailedStatus)\w*(?:Error|Exception|Timeout|Refused|Aborted): (.+)$", result.get("traceback") or "", re.M)
        message = causes[-1] if causes else message
    return message[:2000]


class Refused(ValueError):
    """No plan was submitted."""


class Rejected(ValueError):
    """The manager explicitly rejected a submitted item."""


def idle_blocker(status):
    if status.get("worker_environment_exists") is not True:
        return "Worker environment is not open"
    for key in ("manager_state", "worker_environment_state", "re_state"):
        if status.get(key) != "idle":
            return "The queue is running" if status.get(key) in ("executing_queue", "running", "executing_plan") else "The scan is paused" if status.get(key) == "paused" else f"The worker is not ready ({status.get(key) or 'unknown'})"
    if status.get("running_item_uid"):
        return "An item is running"
    # In a Python worker QueueServer explicitly reports the optional kernel as disabled.
    if status.get("ip_kernel_state") not in (None, "idle", "disabled"):
        return f"IPython kernel: {status['ip_kernel_state']}"
    if status.get("worker_background_tasks"):
        return BACKGROUND_TASKS
    if (status.get("lock") or {}).get("environment"):
        return "Worker environment is locked"
    return None


def pose_key(device):
    return device.removeprefix("sample_")


def check_setpoint(device, value, current):
    """Refuse beamline settings that need staff; the worker and motors keep their own limits."""
    if device == "waxs" and WAXS_BLOCKED_DEG[0] <= value <= WAXS_BLOCKED_DEG[1]:
        raise Refused("The beamstop cannot protect the detector from 10° through 14°")
    if device == "attenuation" and value < 1:
        raise Refused("Attenuation is 1 (none) or more")
    if device == "energy":
        if not 2050 < value < 24001:
            raise Refused("Energy must be between 2050 and 24001 eV")
        if current is None:
            raise Refused("The present energy is unknown, so this change cannot be checked")
        if value == MIRROR_CHANGE_EV or (value > MIRROR_CHANGE_EV) != (current > MIRROR_CHANGE_EV):
            raise Refused("Energies below and above 4 keV need different mirrors, and only staff can change them. Call the local contact of today: the Help page has the number. Your settings here stay")


def device_names(tree, prefix=""):
    for name, description in tree.items():
        path = prefix + name
        yield path, description.get("is_movable") is True
        yield from device_names(description.get("components", {}), path + ".")


class Commissioning:
    def __init__(
        self,
        get,
        execute_item,
        *,
        exposure=None,
        axis=None,
        step=None,
        units=None,
        piezo_jogs=False,
        huber_jogs=False,
        angular_step=None,
    ):
        for name in (exposure, axis):
            if name is not None and not re.fullmatch(r"[A-Za-z]\w*(?:\.[A-Za-z]\w*)*", name):
                raise ValueError("Use a worker device name, not a PV address")
        self.jogs = {}
        if piezo_jogs:
            if axis is not None or units is not None:
                raise ValueError("Use either the piezo panel or a single-axis binding")
            for size in (s for s in (step, angular_step) if s is not None):
                if not math.isfinite(size) or size <= 0:
                    raise ValueError("Jog steps must be positive and finite")
            for name, (default_step, unit) in PIEZO_DEFAULTS.items():
                override = angular_step if unit == "deg" else step
                self.jogs[name] = (default_step if override is None else override, unit)
        elif angular_step is not None:
            raise ValueError("--angular-step-deg requires --piezo-jogs")
        elif axis in PIEZO_DEFAULTS:
            default_step, default_units = PIEZO_DEFAULTS[axis]
            step = default_step if step is None else step
            units = default_units if units is None else units
        if (
            not piezo_jogs
            and any(x is not None for x in (axis, step, units))
            and not (axis and units and step and math.isfinite(step) and step > 0)
        ):
            raise ValueError("A jog requires a verified axis, positive step and motor units")
        if axis:
            self.jogs[axis] = (step, units)
        if huber_jogs:
            if not piezo_jogs:
                raise ValueError('--huber-jogs requires --piezo-jogs')
            for axis_name in ('x', 'y', 'z'):
                self.jogs['stage_' + axis_name] = (0.5, 'mm')
            for axis_name in ('theta', 'chi'):
                self.jogs['stage_' + axis_name] = (angular_step or 0.1, 'deg')
        self.jog_limits = {}
        if piezo_jogs:
            for device, (initial, unit) in self.jogs.items():
                limit = JOG_LIMITS.get(unit, initial)
                if initial > limit:
                    raise ValueError(f'{device}: default jog exceeds {limit} {unit}')
                self.jog_limits[device] = limit
        self.get, self.execute_item = get, execute_item
        self.exposure, self.axis, self.step, self.units = exposure, axis, step, units
        self.command = None
        self.finished_at = None
        self.caps = None
        self.lock = asyncio.Lock()
        self.chamber_active = None
        self.busy_with = None  # async: why nobody else may move the stages now (the sample exchanger has them), or ''

    async def motion_blocker(self, status):
        """As idle_blocker, but a chamber pump or vent alone does not stop sample moves."""
        blocker = idle_blocker(status)
        if (
            blocker == BACKGROUND_TASKS
            and status["worker_background_tasks"] == 1
            and self.chamber_active is not None
            and await self.chamber_active()
        ):
            return None
        return blocker

    async def discover(self):
        plans, devices = await asyncio.gather(
            self.get("plans/allowed"), self.get("devices/allowed")
        )
        names = dict(device_names(devices["devices_allowed"]))
        self.caps = dict(
            plans=sorted(plans["plans_allowed"]),
            # Whether going to a sample can also make its proposal the active one.
            # A wait for a person that ends by itself after some seconds: the name of that parameter, or none.
            wait_timeout=next((p["name"] for p in (plans["plans_allowed"].get("wait_for_go") or {}).get("parameters", [])
                               if p.get("name") in ("timeout_s", "timeout", "timeout_seconds")), ""),
            switches=any(p.get("name") == "proposal"
                         for p in (plans["plans_allowed"].get("load_sample") or {}).get("parameters", [])),
            # Its description names what it can do besides the plain axes.
            fresh_spots="``every``" in ((plans["plans_allowed"].get("acquire_from_spec") or {}).get("description") or ""),
            # Alignment in the queue, with the scans of a film that cannot be aligned left out.
            aligns="align_sample" in plans["plans_allowed"] and "``if_aligned``" in ((plans["plans_allowed"].get("acquire_from_spec") or {}).get("description") or ""),
            # Newer still: an exposure for each angle, and file names of one's own.
            exposures="``exposures``" in ((plans["plans_allowed"].get("acquire_from_spec") or {}).get("description") or ""),
            devices=sorted(names),
            movables=sorted(k for k, movable in names.items() if movable),
            movable=[k for k in (*self.jogs, self.exposure, TOP_EXPOSURE, *SETPOINTS) if names.get(k)],
            setpoints=[k for k in SETPOINTS if names.get(k)],
            jogs=[dict(device=k, step=s, units=u, maximum=self.jog_limits.get(k)) for k, (s, u) in self.jogs.items()],
            exposure=self.exposure,
            top_exposure=TOP_EXPOSURE,
            axis=self.axis,
            step=self.step,
            units=self.units,
        )
        return self.caps

    @property
    def pending(self):
        return self.command and self.command["state"] in ("sending", "accepted", "unknown")

    async def submit(self, action, value, *, exposure_rbv=None, jog_device=None):
        if type(value) not in (float, int) or not math.isfinite(value):
            raise Refused("Enter a finite numeric value")
        if action in ("exposure", "top-exposure"):
            plan, device = "mv", self.exposure if action == "exposure" else TOP_EXPOSURE
            if not 0.0001 <= value <= 2:
                raise Refused("Exposure must be between 0.0001 and 2 seconds")
            if exposure_rbv is None or not math.isfinite(exposure_rbv):
                raise Refused("Camera exposure readback is unavailable")
        elif action == "jog":
            plan, device = "mvr", self.axis if jog_device is None else jog_device
            if not isinstance(device, str) or device not in self.jogs:
                raise Refused("Select a bound jog axis")
            step, _ = self.jogs[device]
            if device in self.jog_limits:
                if not 0 < abs(value) <= self.jog_limits[device]:
                    raise Refused(f'Jog magnitude must be positive and at most {self.jog_limits[device]:g} {self.jogs[device][1]}')
            elif abs(value) != step:
                raise Refused("Only the configured jog step is enabled")
        else:
            raise Refused("Unknown workstation command")
        if not device:
            raise Refused("This control has no commissioned device binding")
        return await self.submit_named(plan, [device, value], device=device, value=value)

    async def submit_setpoint(self, device, value, current):
        if type(value) not in (float, int) or not math.isfinite(value):
            raise Refused("Enter a finite numeric value")
        if device not in SETPOINTS:
            raise Refused("Unknown beamline setting")
        check_setpoint(device, value, current)
        blocker = idle_blocker(await self.get("status"))
        if blocker:  # unlike sample moves, these also wait for a chamber pump or vent
            raise Refused(blocker)
        return await self.submit_named("mv", [device, value], device=device, value=value)

    async def submit_shot(self, detectors, sample):
        """One image as a normal run, like the profile's %snaps, %snapw and %snapsw."""
        if detectors not in SHOTS:
            raise Refused("Choose SAXS, WAXS or both")
        md = {"sample_name": "snapshot"}
        if sample is not None:
            try:
                place = Place.model_validate(dict(sample, updated=0))
            except ValidationError as exc:
                raise Refused("Select the sample again") from exc
            md = {"sample_name": place.name, **place.md(), **({"project_name": place.project} if place.project else {})}
        blocker = idle_blocker(await self.get("status"))
        if blocker:
            raise Refused(blocker)
        if detectors == "cameras":
            return await self.submit_named(
                "camera_snapshot", [], kwargs={"label": "snapshot", "md": md}, value=detectors)
        return await self.submit_named("count", [SHOTS[detectors]], kwargs={"num": 1, "md": md}, value=detectors)

    async def submit_position(self, device, value, current):
        if type(value) not in (float, int) or not math.isfinite(value):
            raise Refused("Enter a finite numeric value")
        if device not in self.jog_limits:
            raise Refused("Select a sample axis")
        if current is None:
            raise Refused("The present position is unknown")
        if device.startswith("stage_"):
            # The worker's Huber axes are laboratory coordinates. The readback is the motor, so
            # only a displacement means the same thing in both.
            plan, amount = "mvr", value - current
        else:
            plan, amount = "mv", value
        return await self.submit_named(plan, [device, amount], device=device, value=value)

    async def submit_named(self, plan, args, *, kwargs=None, device=None, value=None):
        if self.lock.locked() or self.pending:
            raise Refused("A previous command is not yet resolved; check history")
        async with self.lock:
            caps = await self.discover()
            if plan not in caps["plans"] or (device is not None and device not in caps["movable"] and device not in caps["movables"]):
                raise Refused("Required plan or movable device is not allowed for this login")
            blocker = await self.motion_blocker(await self.get("status"))
            if not blocker and self.busy_with and plan not in ("exchange_holder", "return_holder"):
                blocker = await self.busy_with()
            if blocker:
                raise Refused(blocker)
            tag = str(uuid4())
            self.finished_at = None
            self.command = dict(
                sent_at=time.time(),
                state="sending", plan=plan, device=device, value=value, tag=tag, uid=None
            )
            item = dict(item_type="plan", name=plan, args=args, meta={"smi_acquire_command": tag})
            if kwargs:
                item["kwargs"] = kwargs
            try:
                receipt = await self.execute_item(item)
                uid = receipt["item"]["item_uid"]
                if not isinstance(uid, str) or not uid:
                    raise ValueError("Missing item UID")
                if self.command["state"] == "sending":
                    self.command.update(state="accepted", uid=uid)
            except Rejected as exc:
                self.command.update(state="rejected", message=str(exc))
            except (OSError, ValueError, KeyError, TypeError):
                if self.command["state"] == "sending":
                    self.command.update(state="unknown")
            return self.command

    def reconcile(self, history):
        if not self.pending:
            return
        for item in reversed(history):
            uid = item.get("item_uid")
            meta = item.get("meta") or {}
            tags = meta if isinstance(meta, list) else [meta]
            matched = (
                uid == self.command["uid"]
                if self.command["uid"]
                else any(
                    isinstance(m, dict) and m.get("smi_acquire_command") == self.command["tag"]
                    for m in tags
                )
            )
            result = item.get("result") or {}
            if uid and matched and result.get("exit_status"):
                self.command.update(
                    uid=uid,
                    state="finished",
                    outcome=result["exit_status"],
                    run_uids=result.get("run_uids") or [],
                    message=reason(result),
                )
                self.finished_at = time.monotonic()
                return

    def exposure_confirmation(self, value, stamp):
        if (
            not self.finished_at
            or self.command["plan"] != "mv"
            or self.command["device"] != self.exposure
            or self.command.get("outcome") != "completed"
        ):
            return None
        if value is None or stamp <= self.finished_at:
            return "awaiting fresh readback"
        return (
            "matches request"
            if math.isclose(value, self.command["value"], abs_tol=1e-6, rel_tol=1e-5)
            else "differs from request"
        )
