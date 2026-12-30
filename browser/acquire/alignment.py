"""The Alignment page: scans of one motor, the last peak analysis, and moves to a position in it.

The analysis is not made here. smi-plans (`pf`, `LivePF`) publishes it to Redis db 3, and this only reads it.
"""

import asyncio
import math
from typing import Literal

from pydantic import BaseModel, Field

from .commissioning import Refused, idle_blocker, pose_key

RESULT_KEYS = ("swaxsconfig:alignment.pf.latest", "swaxsconfig:alignment.pf.live")
DIRECT_BEAM_KEY = "swaxsstatus:direct_beam"
MAX_POINTS = 1000
# What a scan may read, with the worker's names for it. The detectors take no beam while the direct beam is on.
DETECTORS = {
    "pin_diode": ("Pin diode", ["pin_diode"]),
    "xbpm3": ("Beam monitor 3", ["xbpm3"]),
    "xbpm2": ("Beam monitor 2", ["xbpm2"]),
    "saxs": ("SAXS detector, beam region", ["pil2M"]),
    "waxs": ("WAXS detector", ["pil900KW"]),
}
IMAGING = ("saxs", "waxs")
SLITS = {"wbs", "ssa", "cslit", "eslit", "hfmslit", "vfmslit", "dsa"}
MIRRORS = {"hfm", "vfm", "vdm", "bdm"}
# Set elsewhere, or not a motor to scan.
NOT_SCANNED = {"piezo", "stage", "waxs", "energy", "attenuation", "pil2M", "pil900KW", "pil2M_pos", "OAV", "OAV2"}


def motors(caps):
    """Every motor of the worker that may be scanned. Users scan the piezo and Huber axes, staff the rest."""
    found = [dict(device=j["device"], group="huber" if j["device"].startswith("stage_") else "piezo", units=j["units"], user=True)
             for j in caps["jogs"] if j["device"] in caps["movables"]]
    known = {m["device"] for m in found}
    for name in caps["movables"]:
        root = name.split(".")[0]
        if "." in name and name not in known and root not in NOT_SCANNED and not name.endswith("acquire_time"):
            found.append(dict(device=name, group="slit" if root in SLITS else "mirror" if root in MIRRORS else "other", units="", user=False))
    return found


def detectors(caps, direct):
    return [dict(key=key, name=name, why="The worker does not offer it" if not all(d in caps["devices"] for d in devices)
                 else "Not while the direct beam is on" if direct and key in IMAGING else "")
            for key, (name, devices) in DETECTORS.items()]


class Scan(BaseModel):
    device: str = Field(max_length=100)
    mode: Literal["rel", "abs"] = "rel"
    detector: str
    width: float = Field(100, gt=0, allow_inf_nan=False)
    start: float = Field(0, allow_inf_nan=False)
    stop: float = Field(0, allow_inf_nan=False)
    points: int = Field(21, ge=2, le=MAX_POINTS)
    name: str = Field("", max_length=128)
    first: float | None = Field(None, allow_inf_nan=False)  # go here before a relative scan
    uid: str | None = Field(None, max_length=100)  # the analysis `first` was read from


def clean(value):
    if isinstance(value, list):
        return [clean(v) for v in value[:2000]]
    return value if type(value) in (int, float) and math.isfinite(value) else None


def newest(payloads):
    """The latest published analysis, of a finished scan or one still running. None when nothing was published."""
    found = [p for p in payloads if isinstance(p, dict) and isinstance(p.get("result"), dict)]
    if not found:
        return None
    best = max(found, key=lambda p: str(p.get("updated")))
    r = best["result"]
    numbers = ("peak", "com", "cen", "fwhm", "cen_err", "cen_base", "left_base", "right_base", "fw_base", "r_squared")
    return dict(
        uid=best.get("uid"), scan_id=best.get("scan_id"), updated=best.get("updated"), sample_name=best.get("sample_name"),
        live=best.get("live") is True and best.get("final") is not True, points=best.get("num_points"),
        motor=str(r.get("motor") or ""), detector=str(r.get("detector") or ""), kind=r.get("profile_kind"), model=r.get("model_name"),
        slope=r.get("derivative") is True, fit_ok=r.get("fit_success") is True, message=str(r.get("message") or "")[:300],
        **{k: clean(r.get(k)) for k in numbers}, **{k: clean(r.get(k) or []) for k in ("x", "y", "yerr", "fit_x", "fit_y")})


def device_of(motor, caps):
    """The worker's name for the motor an analysis names, or None when it is not one Finch may move."""
    base = motor
    for tail in ("_user_setpoint", "_setpoint", "_readback"):
        base = base.removesuffix(tail)
    dotted = base.replace(".", "_")
    for name in (base, dotted, "sample_" + dotted, "stage_" + dotted.removeprefix("huber_")):
        if name in caps["movables"]:
            return name
    # The scan records wbs_h for the worker's wbs.h.
    return next((name for name in caps["movables"] if name.replace(".", "_") == dotted), None)


async def stored(acq):
    """Whether the direct beam is on, and the newest analysis."""
    direct, *payloads = await asyncio.to_thread(acq.store.read, 3, DIRECT_BEAM_KEY, *RESULT_KEYS)
    return (direct if isinstance(direct, dict) else None), newest(payloads)


async def read(acq, resource):
    caps = acq.backend.controls.caps or await acq.backend.controls.discover()
    direct, shown = await stored(acq)
    if resource == "alignment-setup":
        return dict(motors=motors(caps), detectors=detectors(caps, bool(direct and direct.get("active") is True)))
    return dict(direct_beam=direct, result=shown, device=shown and device_of(shown["motor"], caps))


def check_move(shown, value, current, limit):
    """Where an analysis may send the motor: inside what the scan covered, and from where the scan was taken."""
    xs = [x for x in (shown or {}).get("x", []) if x is not None]
    if len(xs) < 2 or max(xs) <= min(xs):
        raise Refused("There is no scan to move by")
    low, high = min(xs), max(xs)
    span = high - low
    if not low - span / 10 <= value <= high + span / 10:
        raise Refused("That is outside what this scan covered. Scan again around the place you want")
    if current is not None:
        if not low - span <= current <= high + span:
            raise Refused("The stage has moved since this scan. Scan again before moving by it")
        if limit and abs(value - current) > limit:
            raise Refused(f"That is {abs(value - current):g} away. At most {limit:g} at a time")


def move_item(device, value, current, group="piezo"):
    if group == "slit":
        return dict(item_type="plan", name="move_slit", args=[device, value])
    if group in ("mirror", "other"):
        raise Refused("Finch does not move this motor. Use the staff screens in Phoebus")
    if device.startswith("stage_"):
        if current is None:
            raise Refused("The present position is unknown")
        return dict(item_type="plan", name="mvr", args=[device, value - current])
    return dict(item_type="plan", name="mv", args=[device, value])


async def where(acq, device):
    """The present readback of a piezo or Huber axis, else None."""
    if device not in acq.backend.controls.jog_limits:
        return None
    return (await acq.current_pose()).get(pose_key(device))


def refuse_staff(device, caps, staff):
    found = {m["device"]: m for m in motors(caps)}.get(device)
    if not found:
        raise Refused("The worker does not offer this motor")
    if not found["user"] and staff is not True:
        raise Refused("Only the fine and coarse stages can be used without staff tools")
    return found


def same_analysis(shown, uid, device, caps):
    if not shown or shown["uid"] != uid or device_of(shown["motor"], caps) != device:
        raise Refused("A newer analysis has arrived. Look at it and choose again")


async def move(acq, body):
    """Move the scanned motor to a position of the last analysis, after the press that asked for it."""
    ctrl = acq.backend.controls
    caps = ctrl.caps or await ctrl.discover()
    device, value = body["device"], body["value"]
    if type(value) not in (int, float) or not math.isfinite(value):
        raise Refused("Enter a finite numeric value")
    group = refuse_staff(device, caps, body.get("staff"))["group"]
    shown = (await stored(acq))[1]
    same_analysis(shown, body.get("uid"), device, caps)
    current = await where(acq, device)
    check_move(shown, value, current, ctrl.jog_limits.get(device))
    item = move_item(device, value, current, group)
    if item["name"] not in caps["plans"]:
        raise Refused("The worker cannot move this yet. Reload the profile after its update")
    return await ctrl.submit_named(item["name"], item["args"], device=device, value=value)


def plan(scan, caps, staff, direct, current, shown, limit):
    """Queue items for one alignment scan, or a refusal."""
    found = refuse_staff(scan.device, caps, staff)
    reading = {d["key"]: d for d in detectors(caps, direct)}.get(scan.detector)
    if not reading:
        raise Refused("Choose what to read")
    if reading["why"]:
        raise Refused(f"{reading['name']}: {reading['why'][0].lower()}{reading['why'][1:]}")
    names = DETECTORS[scan.detector][1]
    if scan.mode == "abs":
        if found["group"] == "huber":
            raise Refused("The coarse stage is scanned around where it is, not between positions")
        if scan.stop == scan.start:
            raise Refused("Start and end are the same")
        if limit and current is None:
            raise Refused("The present position is unknown")
        if limit and max(abs(scan.start - current), abs(scan.stop - current)) > limit:
            raise Refused(f"That reaches more than {limit:g} from here. At most {limit:g} at a time")
        args = [names, scan.device, scan.start, scan.stop]
    else:
        if limit and scan.width / 2 > limit:
            raise Refused(f"At most {2 * limit:g} wide")
        args = [names, scan.device, -scan.width / 2, scan.width / 2]
    md = dict(sample_name=scan.name.strip() or "alignment", purpose="alignment")
    items = [dict(item_type="plan", name="scan" if scan.mode == "abs" else "rel_scan", args=args, kwargs=dict(num=scan.points, md=md))]
    if scan.first is not None:
        if scan.mode == "abs":
            raise Refused("Moving first goes only with a scan around the present position")
        if found["group"] == "huber":
            raise Refused("The coarse stage moves by a distance, which may be wrong by the time the queue gets there. Press Move first, then scan")
        same_analysis(shown, scan.uid, scan.device, caps)
        check_move(shown, scan.first, current, limit)
        items.insert(0, move_item(scan.device, scan.first, current, found["group"]))
    return items


async def scan(acq, body):
    """Run an alignment scan at once when nothing else runs, or add it to the queue."""
    ctrl, now = acq.backend.controls, body.get("now") is True
    draft = Scan.model_validate(body["scan"])
    caps = await ctrl.discover()
    direct, shown = await stored(acq)
    current = await where(acq, draft.device)
    items = plan(draft, caps, body.get("staff"), bool(direct and direct.get("active") is True), current, shown, ctrl.jog_limits.get(draft.device))
    missing = {i["name"] for i in items} - set(caps["plans"])
    if missing:
        raise Refused(f"The worker does not offer {', '.join(sorted(missing))}")
    if now:
        if len(items) != 1:
            raise Refused("Moving first goes through the queue")
        blocker = idle_blocker(await acq.backend.read("status"))
        if blocker:
            raise Refused(blocker)
        return dict(await ctrl.submit_named(items[0]["name"], items[0]["args"], kwargs=items[0]["kwargs"], value=draft.name or "alignment"))
    status = await acq.backend.read("status")
    if len(items) > 1 and (status.get("plan_queue_mode") or {}).get("ignore_failures") is not False:
        raise Refused("The queue must stop when a scan fails. Ask staff to change its mode")
    if acq.add_batch is None:
        raise Refused("Adding to the queue was not enabled at launch")
    await acq.enqueue(items)
    return dict(message="Added the alignment scan. " + ("It starts by itself." if status.get("queue_autostart_enabled") else "Now press Start in the queue bar at the top."))
