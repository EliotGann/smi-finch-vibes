"""The Beam setup page for staff: places kept in Redis, what the worker publishes, and the plans and functions of the setup steps."""

import asyncio
import json
import math
import time
from uuid import uuid4
import zlib

from epics import ca, caget
import numpy as np

from .addresses import BOOK
from .beamline_status import login_records
from .commissioning import Refused, check_setpoint
from .samples import PREFIX

PUBLISHED = "swaxsstatus:setup"  # the worker writes it after every setup plan and function; Redis db 3
INTERRUPTED = "swaxsstatus:direct_beam_shot"  # active: a direct beam shot was cut off, foils may be in and the beamstop out
PLACES = PREFIX + "setup_places"  # db 2, beside the samples, but not tied to a holder
AXES = ("piezo_x", "piezo_y", "piezo_z", "stage_x", "stage_y", "stage_z")
BEAMSTOP_AXES = ("rod_x", "pin_x", "pin_y", "waxs_bs_x", "waxs_bs_y")
MOST_PLACES, LONGEST = 50, 40
CHECK_MM = 1.0  # the 2M in Z further than this from where the beamstop was last set: staff should look at it
HOLD = 0.8  # once shown, the reminder stays until the detector is this part of the limit from there: a readback that flickers cannot switch it
STEPS_KEY = PREFIX + "setup_steps"  # db 2: the ticks of the checklist for one setup day, {step: {by, at}}, the same for everybody
STEP_COUNT = 15
REFERENCE = PREFIX + "beamstop_reference"  # db 2: {z, at, by, how}, how is "saved" (seen in the worker's records) or "confirmed" (staff said it is fine)


def text(body, key, longest, *, required=True):
    value = body.get(key)
    value = value.strip() if isinstance(value, str) else ""
    if required and not value:
        raise Refused(f"Enter {key}")
    if len(value) > longest or not value.isprintable():
        raise Refused(f"Use {key} of up to {longest} printable characters")
    return value


def number(body, key, low, high, what=None):
    value = body.get(key)
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise Refused(f"{what or key.capitalize()} must be a number from {low:g} to {high:g}")
    return value


def detector(body, both=False):
    found = body.get("det")
    if found not in ("saxs", "waxs", *(("both",) if both else ())):
        raise Refused("Choose SAXS or WAXS" + (", or both" if both else ""))
    return found


class Places:
    """Positions of both stages under a name. One key, edited by one person at a time."""

    def __init__(self, client):
        self.client = client

    def close(self):
        self.client.close()

    def read(self):
        raw = self.client.get(PLACES)
        return json.loads(raw) if raw else []

    def edit(self, op, body, pose=None):
        places = self.read()
        found = next((p for p in places if p["id"] == body.get("id")), None)
        if found is None and (op != "save" or body.get("id")):
            raise Refused("This place is no longer in the list")
        name = text(body, "name", LONGEST) if op == "rename" or (op == "save" and found is None) else ""
        if name and any(p["name"].casefold() == name.casefold() and p is not found for p in places):
            raise Refused(f"There is a place called {name} already")
        if op == "delete":
            places.remove(found)
        elif op == "rename":
            found["name"] = name
        elif found:
            found.update(pose=pose, saved=time.time())
        elif len(places) >= MOST_PLACES:
            raise Refused("There are too many places. Delete one first")
        else:
            places.append(dict(id=uuid4().hex[:8], name=name, pose=pose, saved=time.time()))
        self.client.set(PLACES, json.dumps(places))
        return places


def millimetres(a, b):
    """Both distances in the same form: whole millimetres, or one decimal when they are close."""
    digits = 1 if abs(a - b) < 10 else 0
    return f"{a:.{digits}f} mm", f"{b:.{digits}f} mm"


def saved_z(published):
    """The newest beamstop position the worker saved and nobody took back, as {z, at}."""
    found = [r for r in (published or {}).get("saved") or [] if r.get("what") == "beamstop" and not r.get("undone")
             and isinstance(r.get("z"), (int, float)) and isinstance(r.get("at"), (int, float))]
    return max(found, key=lambda r: r["at"], default=None)


class Reference:
    """The distance at which the beamstop was last known to be right. One key, so it counts for every window and survives a restart."""

    def __init__(self, client):
        self.client = client

    def read(self, published):
        raw = self.client.get(REFERENCE)
        kept = json.loads(raw) if raw else None
        for record in (published or {}).get("saved") or []:  # taken back: it is no longer the place of the beamstop
            if kept and kept["how"] == "saved" and record.get("what") == "beamstop" and record.get("undone") and record.get("at") == kept["at"]:
                self.client.delete(REFERENCE)
                kept = None
        new = saved_z(published)
        if new and (kept is None or new["at"] > kept["at"]):
            kept = dict(z=new["z"], at=new["at"], by=new.get("by"), how="saved")
            self.client.set(REFERENCE, json.dumps(kept))
        return kept

    def confirm(self, z, by):
        self.client.set(REFERENCE, json.dumps(dict(z=z, at=time.time(), by=by, how="confirmed")))


def reminder(z, moving, reference, shown=False):
    """What to tell everybody when the 2M moved a long way since the beamstop was set, or None. It never blocks anything."""
    if reference is None or z is None or moving is not False:
        return None  # nothing saved yet, no reading, or still moving
    far = abs(z - reference["z"])
    if far <= (CHECK_MM * HOLD if shown else CHECK_MM):
        return None
    before, now = millimetres(reference["z"], z)
    return dict(was=reference["z"], now=z, text=f"The SAXS detector moved from {before} to {now} since the beamstop was last set. Ask staff to check it before measuring.")


class Progress:
    """Which steps of the setup are ticked as done, by whom and when. Shared by every window until somebody starts over."""

    def __init__(self, client):
        self.client = client

    def read(self):
        raw = self.client.get(STEPS_KEY)
        return json.loads(raw) if raw else {}

    def mark(self, n, done, by):
        steps = self.read()
        steps.pop(str(n), None)
        if done:
            steps[str(n)] = dict(by=by, at=time.time())
        self.client.set(STEPS_KEY, json.dumps(steps))
        return steps

    def clear(self):
        self.client.delete(STEPS_KEY)
        return {}


async def who(acq):
    try:
        return (await asyncio.to_thread(login_records, acq.store, "username"))[0] or "staff"
    except Exception:
        return "staff"


# Shapes and the pixels of the 900KW that always count, as (column, row); smi-tiled masks the same.
SHAPES = dict(saxs=(1679, 1475), waxs=(619, 1475))
HOT = dict(saxs=(), waxs=((178, 8), (220, 35), (1, 105), (372, 292), (220, 316), (1072, 580)))


def from_detector(det, last):
    """The picture of this shot straight from the detector, when the worker could not hand it over."""
    address = BOOK.get(f"{det}_picture")
    if not address:
        raise Refused("The addresses of the detector pictures are not in Redis yet")
    if address.startswith("pva://"):
        from p4p.client.thread import Context
        with Context("pva") as context:
            data = np.asarray(context.get(address.removeprefix("pva://"), timeout=3))
    else:
        ca.use_initial_context()
        values = caget(address, timeout=5, connection_timeout=2)
        data = None if values is None else np.asarray(values)
    if data is None or data.size != math.prod(SHAPES[det]):
        raise Refused("The detector did not answer with a picture")
    # The waveform of the 900KW is turned by 90 or 270 degrees on its way: the brightest pixel, as the worker noted it, says which way.
    data, (col, row) = np.array(data, dtype="<i4"), (int(v) for v in last["peak"])
    turned, top = data.reshape(SHAPES[det][::-1]), last["peak_rate"] * last["exposure"]
    found = [a for a in (data.reshape(SHAPES[det]), np.rot90(turned), np.rot90(turned, -1)) if abs(float(a[row, col]) - top) <= 0.5]
    if len(found) != 1:
        raise Refused("The detector has taken another picture since this shot" if not found else "It is not clear which way the picture is turned")
    data = np.ascontiguousarray(found[0]).copy()
    for col, row in HOT[det]:
        data[max(row - 2, 0):row + 3, max(col - 2, 0):col + 3] = -1
    return data


class Pictures:
    """The last setup image of each detector, cut to a size a browser can draw. Blocks keep the largest count, so no peak is lost."""

    def __init__(self):
        self.kept, self.parameters = {}, {}  # the pictures read last; what the worker's plans take, looked at every 30 s

    def read(self, store, det, params):
        key = f"{PUBLISHED}:image:{det}"
        (info, published), (raw,) = store.ask(3, key + ":info", PUBLISHED), store.raw(3, key)
        last = ((published or {}).get("last") or {}).get(det) or {}
        if last.get("uid") and (not info or raw is None or info.get("uid") != last["uid"]):
            info, raw = dict(uid=last["uid"], at=last.get("at")), None
        elif not info or raw is None:
            raise Refused(f"There is no setup picture of the {det.upper()} detector yet")
        stamp = (info.get("uid"), info.get("at"))
        if self.kept.get(det, (None,))[0] != stamp:
            if raw is None:
                try:
                    data = from_detector(det, last)
                except Exception as exc:
                    why = str(exc) if isinstance(exc, Refused) else f"The detector could not be asked ({type(exc).__name__})"
                    raise Refused(f"{why}. {(published or {}).get('no_picture') or 'The worker did not hand the picture over'}") from exc
            else:
                rows, cols = info["shape"]
                data = np.frombuffer(zlib.decompress(raw), "<i4").reshape(rows, cols)
            self.kept[det] = stamp, data
        data = self.kept[det][1]
        rows, cols = data.shape
        x0, x1 = (max(0, min(cols, int(params.get(k, d)))) for k, d in (("x0", 0), ("x1", cols)))
        y0, y1 = (max(0, min(rows, int(params.get(k, d)))) for k, d in (("y0", 0), ("y1", rows)))
        x0, y0 = min(x0, cols - 1), min(y0, rows - 1)
        part = data[y0:max(y1, y0 + 1), x0:max(x1, x0 + 1)]
        block = max(1, math.ceil(max(part.shape) / max(100, min(1000, int(params.get("cells", 600))))))
        if block > 1:
            tall, wide = -(-part.shape[0] // block) * block, -(-part.shape[1] // block) * block
            part = np.pad(part, ((0, tall - part.shape[0]), (0, wide - part.shape[1])), constant_values=-1)
            part = part.reshape(tall // block, block, wide // block, block).max(axis=(1, 3))
        row, col = np.unravel_index(int(np.argmax(data)), data.shape)
        return dict(uid=info.get("uid"), at=info.get("at"), shape=[rows, cols], x0=x0, y0=y0, block=block, z=part.tolist(),
                    top=int(data.max()), top_at=[int(col), int(row)])


async def has_parameter(acq, plan, name):
    """Whether the worker's plan has this parameter: a newer profile than the one that is running may not."""
    known = acq.pictures.parameters
    if time.monotonic() - known.get("at", -math.inf) > 30:
        listed = (await acq.backend.controls.get("plans/allowed"))["plans_allowed"]
        known.update(at=time.monotonic(), plans={k: {p.get("name") for p in (v or {}).get("parameters", [])} for k, v in listed.items()})
    return name in known["plans"].get(plan, ())


async def read(acq, resource, params):
    """The resources of the page that only look."""
    if resource == "setup-image":
        det = detector(dict(det=params.get("det")))
        return await asyncio.to_thread(acq.pictures.read, acq.store, det, params)
    published, shot = await asyncio.to_thread(acq.store.read, 3, PUBLISHED, INTERRUPTED)
    return dict(published=published, interrupted=shot if isinstance(shot, dict) and shot.get("active") else None, places=await asyncio.to_thread(acq.places().read),
                keep_foils=await has_parameter(acq, "setup_back", "keep_foils"), steps=await asyncio.to_thread(Progress(acq.places().client).read))


async def place(acq, body):
    op = body.get("op")
    if op not in ("save", "go", "rename", "delete"):
        raise Refused("Unknown place action")
    if op == "go":
        found = next((p for p in await asyncio.to_thread(acq.places().read) if p["id"] == body.get("id")), None)
        if not found:
            raise Refused("This place is no longer in the list")
        return await acq.go_back(dict(pose=found["pose"]))
    pose = None
    if op == "save":
        pose = await acq.current_pose()
        if any(not isinstance(pose.get(a), (int, float)) for a in AXES):
            raise Refused("A stage position cannot be read, so nothing was saved")
        pose = {a: pose[a] for a in AXES}
    return dict(places=await asyncio.to_thread(acq.places().edit, op, body, pose))


async def plan(acq, name, args, value, kwargs=None):
    ctrl = acq.backend.controls
    if name not in (ctrl.caps or await ctrl.discover())["plans"]:
        raise Refused(f"The worker does not offer {name} yet")
    await acq.refuse_direct_beam()
    return await ctrl.submit_named(name, args, kwargs=kwargs, value=value)


async def function(acq, name, /, **kwargs):
    if acq.controls is None:
        raise Refused("Functions of the worker cannot be called from here")
    return await acq.controls.call(name, **kwargs)


async def act(acq, body):
    """One step of the procedure. The worker checks again; these refusals only save a round trip."""
    action = body.get("action")
    if action == "place":
        return await place(acq, body)
    if action == "energy":
        value = number(body, "energy", 2050, 24001, "Energy")
        check_setpoint("energy", value, (await acq.beamline_state(max_age=0)).get("energy"))
        return await plan(acq, "setup_energy", [value], value)
    if action == "shot":
        det, kwargs = detector(body, both=True), {}
        if body.get("attenuation") is not None:
            kwargs["attenuation"] = number(body, "attenuation", 1, 1e9, "Attenuation")
        if label := text(body, "label", 80, required=False):
            kwargs["label"] = label
        return await plan(acq, "setup_shot", [det, number(body, "exposure", 0.001, 60, "Exposure")], det, kwargs)
    if action == "direct_beam":
        det = detector(body)
        return await plan(acq, "setup_direct_beam", [det, number(body, "exposure", 0.001, 60, "Exposure")], det)
    if action == "move":
        if body.get("axis") not in BEAMSTOP_AXES:
            raise Refused("Choose a beamstop axis")
        value = number(body, "value", -1000, 1000, "Position")
        return await plan(acq, "setup_move", [body["axis"], value], value)
    if action == "scan":
        det = detector(body)
        return await plan(acq, "setup_scan_beamstop", [det], det)
    if action == "back":
        return await plan(acq, "setup_back", [], "back")
    if action == "beamstop_in":  # the attenuation stays: the setup goes on
        if not await has_parameter(acq, "setup_back", "keep_foils"):
            raise Refused("The worker cannot put the beamstop in and keep the attenuation yet: it needs the new profile. Finish takes the attenuators out too")
        return await plan(acq, "setup_back", [], "beamstop in", dict(keep_foils=True))
    if action == "feedback":
        return await plan(acq, "feedback_on" if body.get("on") is True else "feedback_off", [], "feedback")
    if action == "step":
        n = body.get("n")
        if type(n) is not int or not 1 <= n <= STEP_COUNT or not isinstance(body.get("done"), bool):
            raise Refused("Choose a step from 1 to 15")
        return dict(steps=await asyncio.to_thread(Progress(acq.places().client).mark, n, body["done"], await who(acq)))
    if action == "steps_clear":
        return dict(steps=await asyncio.to_thread(Progress(acq.places().client).clear))
    if action == "beamstop_fine":
        status = await acq.beamline_state(max_age=0)
        if status.get("saxs_z") is None or status.get("saxs_moving") is not False:
            raise Refused("The distance of the 2M cannot be read now, or the detector is moving")
        await asyncio.to_thread(acq.reference().confirm, status["saxs_z"], await who(acq))
        acq.beamline_time = -math.inf
        return dict(message="The reminder is off for this distance")
    if action in ("save_beamstop", "waxs_here", "undo"):
        name = dict(save_beamstop="setup_save_beamstop", waxs_here="setup_waxs_beamstop_here", undo="setup_undo")[action]
        return dict(result=await function(acq, name))
    if action == "save_center":
        det = detector(body)
        return dict(result=await function(acq, "setup_save_center", det=det, x=number(body, "x", 0, 10000), y=number(body, "y", 0, 10000)))
    if action == "snapshot":
        return dict(result=await function(acq, "snapshot_save", name=text(body, "name", 80), note=text(body, "note", 200, required=False)))
    raise Refused("Unknown setup action")
