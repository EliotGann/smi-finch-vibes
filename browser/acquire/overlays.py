"""Beam marks: the camera's own overlays, so Finch, Phoebus and the IOC share one beam position.

Overlays 1 to 4 follow ROI1 to ROI4 through EPICS links, so for those the ROI is written. Positions
are given to the browser in pixels of the image it shows, which may be mirrored and subsampled.
"""

import math

from . import readbacks
from .camera import stride_for_max_dim
from .commissioning import Refused
from .readbacks import number

LINKED = 4
ON_AXIS = tuple(range(1, 9))
TOP_PATH, TOP_BEAM = 1, 4  # above the sample: where the beam passes, and its nominal centre
FIELDS = dict(x="PositionX", y="PositionY", width="SizeX", height="SizeY")
ROI_FIELDS = dict(x="MinX", y="MinY", width="SizeX", height="SizeY")


def pvs(prefix, numbers):
    found = dict(columns=prefix + "cam1:SizeX_RBV", rows=prefix + "cam1:SizeY_RBV",
                 route=prefix + "Pva1:NDArrayPort_RBV", flip=prefix + "Trans1:Type")
    for n in numbers:
        base = f"{prefix}Over1:{n}:"
        found[f"{n}_name"], found[f"{n}_shown"] = base + "Name_RBV", base + "Use_RBV"
        found.update({f"{n}_{key}": base + field + "_RBV" for key, field in FIELDS.items()})
    return found


def view(raw, max_dim):
    """Size of the full frame, how far it is subsampled, and whether it is mirrored."""
    columns, rows = number(raw["columns"]), number(raw["rows"])
    route, flip = raw["route"], raw["flip"]
    if not columns or not rows or route not in ("PS1", "OVER1", "TRANS1"):
        return None
    if route == "TRANS1" and flip not in ("None", "Mirror"):
        return None  # a rotation this module does not describe
    return dict(columns=columns, rows=rows, stride=stride_for_max_dim(columns, rows, max_dim),
                mirrored=route == "TRANS1" and flip == "Mirror")


def parse(raw, numbers, max_dim):
    frame = view(raw, max_dim)
    marks = []
    for n in numbers:
        box = {key: number(raw[f"{n}_{key}"]) for key in FIELDS}
        if frame is None or None in box.values():
            continue
        x = box["x"] + box["width"] / 2
        if frame["mirrored"]:
            x = frame["columns"] - x
        stride = frame["stride"]
        marks.append(dict(
            n=n, name=raw[f"{n}_name"] or f"Overlay {n}", shown=raw[f"{n}_shown"] == "Yes",
            center=[x / stride, (box["y"] + box["height"] / 2) / stride],
            size=[box["width"] / stride, box["height"] / stride],
            pixels=[box["width"], box["height"]]))
    return marks


def read(prefix, numbers, max_dim):
    return parse(readbacks.read_many(pvs(prefix, numbers)), numbers, max_dim)


def active(marks):
    """The one shown overlay. With none or several there is no single beam position."""
    shown = [mark for mark in marks if mark["shown"]]
    return shown[0] if len(shown) == 1 else None


def put(pv, value):
    from epics import caput, ca

    ca.use_initial_context()
    if caput(pv, value, wait=True, timeout=2, connection_timeout=1) != 1:
        raise TimeoutError(f"{pv} did not confirm")


def choose(prefix, n):
    if n not in ON_AXIS:
        raise Refused("Unknown overlay")
    for other in ON_AXIS:
        if other != n:
            put(f"{prefix}Over1:{other}:Use", 0)
    put(f"{prefix}Over1:{n}:Use", 1)


def adjust(prefix, n, numbers, max_dim, *, move=(0, 0), grow=(0, 0), center=None):
    """Move or resize in full camera pixels as seen on screen, or centre it on a displayed pixel."""
    values = (*move, *grow, *(center or ()))
    if n not in numbers or len(values) not in (4, 6) or not all(
            type(v) in (int, float) and math.isfinite(v) for v in values):
        raise Refused("Unknown overlay change")
    raw = readbacks.read_many(pvs(prefix, numbers))
    frame = view(raw, max_dim)
    box = {key: number(raw[f"{n}_{key}"]) for key in FIELDS}
    if frame is None or None in box.values():
        raise Refused("The overlay or the camera routing cannot be read")
    middle = [box["x"] + box["width"] / 2, box["y"] + box["height"] / 2]
    if center:
        middle = [center[0] * frame["stride"], center[1] * frame["stride"]]
        if frame["mirrored"]:
            middle[0] = frame["columns"] - middle[0]
    middle[0] += -move[0] if frame["mirrored"] else move[0]
    middle[1] += move[1]
    new = dict(width=box["width"] + grow[0], height=box["height"] + grow[1])
    new.update(x=middle[0] - new["width"] / 2, y=middle[1] - new["height"] / 2)
    new = {key: round(value) for key, value in new.items()}
    if (min(new["width"], new["height"]) < 1 or min(new["x"], new["y"]) < 0
            or new["x"] + new["width"] > frame["columns"] or new["y"] + new["height"] > frame["rows"]):
        raise Refused("That would put the beam mark outside the image")
    base, fields = (f"{prefix}ROI{n}:", ROI_FIELDS) if n <= LINKED else (f"{prefix}Over1:{n}:", FIELDS)
    for key, value in new.items():
        if value != box[key]:
            put(base + fields[key], value)
