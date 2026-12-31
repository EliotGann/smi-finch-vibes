"""A bar from a photo. Offline: where each sample sits along the bar, in millimetres. At the beamline: two clicks on the
camera, at the two ends, turn that into positions of both stages. Pure geometry, plus the small store of photos and marks."""

import base64
from io import BytesIO
import json
import math
import time
from typing import Annotated, Literal

import numpy
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .commissioning import Refused
from .fill_bar import AXES, POSE, beyond, finite

PREFIX = "swaxsphotos:"
MAX_BYTES = 3_000_000
LARGEST = 3000  # pixels on the long side; the browser shrinks to about 2500
MOST_PHOTOS = 40
MOST_KINDS = 12
LENGTH_CHECK, LENGTH_REFUSE = 0.005, 0.03  # of the bar's length: looked at again, or refused
TILT_CHECK, TILT_REFUSE = 1.0, 3.0  # degrees away from the stage's X axis
BIG_STEP = 3000.0  # µm: a longer move along the bar is made by the coarse stage

Number = Annotated[float, Field(allow_inf_nan=False, ge=-1e7, le=1e7)]
Point = tuple[Number, Number]


class Spec(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Mark(Spec):
    id: Annotated[str, StringConstraints(max_length=40)]
    name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=128)] = ""
    c: Point  # centre in the photo, pixels
    e: tuple[Point, Point] | None = None  # the two ends of a dragged width


class Marks(Spec):
    length: Annotated[float, Field(gt=0, le=2000, allow_inf_nan=False)] | None = None
    width: Annotated[float, Field(gt=0, le=500, allow_inf_nan=False)] | None = None
    kind: Annotated[str, StringConstraints(strip_whitespace=True, max_length=64)] = ""
    outboard: Literal["A", "B", "?"] | None = None
    edge: Literal["top", "bottom"] | None = None  # which long edge of the mounted bar the corners A and B are on
    mirrored: bool = False
    a: Point | None = None  # the corner of end A on that edge
    b: Point | None = None
    corners: list[Point] = Field([], max_length=2)  # the other corner at each end, to straighten a photo taken at an angle
    samples: list[Mark] = Field([], max_length=400)


class Camera(Spec):
    """The calibration of the camera as the page has it: pixels for a step of the stage."""
    matrix: tuple[tuple[Number, Number], tuple[Number, Number]]
    huber_matrix: tuple[tuple[Number, Number], tuple[Number, Number]] | None = None


def decimals(value, digits=3):
    return None if value is None else round(float(value), digits)


def known(pose):
    return {k: float(v) for k, v in (pose or {}).items() if k in POSE and finite(v)}


# -- the photo

def homography(source, target):
    """The 3x3 map of four or more points of the photo onto the plane of the bar (normalised DLT)."""
    source, target = numpy.asarray(source, float), numpy.asarray(target, float)

    def normal(points):
        centre = points.mean(axis=0)
        scale = math.sqrt(2) / max(numpy.sqrt(((points - centre) ** 2).sum(axis=1)).mean(), 1e-9)
        return numpy.array([[scale, 0, -scale * centre[0]], [0, scale, -scale * centre[1]], [0, 0, 1]])
    ts, tt = normal(source), normal(target)
    one = numpy.ones((len(source), 1))
    p, q = (numpy.hstack([source, one]) @ ts.T)[:, :2], (numpy.hstack([target, one]) @ tt.T)[:, :2]
    rows = []
    for (x, y), (u, v) in zip(p, q):
        rows += [[x, y, 1, 0, 0, 0, -u * x, -u * y, -u], [0, 0, 0, x, y, 1, -v * x, -v * y, -v]]
    h = numpy.linalg.svd(numpy.array(rows))[2][-1].reshape(3, 3)
    return numpy.linalg.inv(tt) @ h @ ts


def left_of(a, b, p):
    """Positive when p is on the left of the way from a to b on the screen (the y axis of a photo points down)."""
    return (p[0] - a[0]) * (b[1] - a[1]) - (p[1] - a[1]) * (b[0] - a[0])


class Frame:
    """From pixels of the photo to (s, t): millimetres from corner A along the edge to corner B, and across, positive to the left of the way from A to B."""

    def __init__(self, marks):
        if marks.a is None or marks.b is None or marks.length is None:
            raise ValueError("Click both corners and give the length of the bar")
        self.length, self.mode, self.skew, self.flip = marks.length, "line", None, -1.0 if marks.mirrored else 1.0
        if math.dist(marks.a, marks.b) < 20:
            raise ValueError("The two corners are almost at the same place in the photo")
        d = numpy.array(marks.b) - marks.a
        self.a_px, self.b_px, self.angle, self.scale = tuple(marks.a), tuple(marks.b), math.degrees(math.atan2(d[1], d[0])), self.length / math.hypot(*d)
        self.e1, self.e2, self.side = d / math.hypot(*d), numpy.array([d[1], -d[0]]) / math.hypot(*d), None
        if marks.corners:
            if len(marks.corners) != 2 or not marks.width:
                raise ValueError("Straightening needs both of the other corners and the width of the bar")
            a2, b2 = sorted(marks.corners, key=lambda c: math.dist(c, marks.a) - math.dist(c, marks.b))
            sides = [left_of(marks.a, marks.b, c) for c in (a2, b2)]
            if sides[0] * sides[1] <= 0:
                raise ValueError("The other two corners must be on the same side of the line from A to B")
            self.side = 1.0 if sides[0] > 0 else -1.0
            w = self.side * marks.width
            self.h, self.mode = homography([marks.a, marks.b, a2, b2], [(0, 0), (marks.length, 0), (0, w), (marks.length, w)]), "corners"
            ends = [math.dist(marks.a, a2), math.dist(marks.b, b2)]
            self.skew = max(ends) / min(ends)

    def to_bar(self, p):
        if self.mode == "corners":
            x, y, w = self.h @ [p[0], p[1], 1.0]
            return float(x / w), float(y / w) * self.flip
        q = numpy.array(p, float) - self.a_px
        return float(q @ self.e1 * self.scale), float(q @ self.e2 * self.scale) * self.flip


def solve(marks):
    """Each marked sample as millimetres along the bar (and across it), its width, the gaps, and what looks wrong."""
    frame, rows, warnings = Frame(marks), [], []
    for m in marks.samples:
        s, t = frame.to_bar(m.c)
        width = abs(frame.to_bar(m.e[1])[0] - frame.to_bar(m.e[0])[0]) if m.e else None
        rows.append(dict(id=m.id, name=m.name, s=s, t=t, width=width))
    rows.sort(key=lambda r: r["s"])
    for before, now in zip(rows, rows[1:]):
        now["pitch"] = now["s"] - before["s"]
        if before["width"] and now["width"]:
            now["gap"] = now["pitch"] - (before["width"] + now["width"]) / 2
            if now["gap"] < 0:
                warnings.append(f"{before['name'] or 'A sample'} and {now['name'] or 'the next one'} overlap by {-now['gap']:.1f} mm")
    for r in rows:
        if r["s"] < -2 or r["s"] > marks.length + 2:
            warnings.append(f"{r['name'] or 'A sample'} is {-min(r['s'], marks.length - r['s']):.1f} mm outside the bar: is a corner or the length wrong?")
    names = [r["name"] for r in rows if r["name"]]
    twice = sorted({n for n in names if [x.casefold() for x in names].count(n.casefold()) > 1})
    if twice:
        warnings.append("Used twice: " + ", ".join(twice))
    if len(names) < len(rows):
        warnings.append(f"{len(rows) - len(names)} without a name")
    if frame.skew and frame.skew > 1.03:
        warnings.append(f"The photo was taken at an angle: one end looks {100 * (frame.skew - 1):.0f}% shorter than the other. The corners straighten that, for a flat bar")
    if marks.outboard is None:
        warnings.append("Which end is outboard when the bar is mounted?")
    if marks.edge is None:
        warnings.append("Are the two corners on the top edge or the bottom edge of the mounted bar?")
    across = frame.side and frame.side * frame.flip or (sum(r["t"] for r in rows) / len(rows) if rows else 0)
    right = across < -0.5 if abs(across) > 0.5 else None  # the body of the bar is on the right of the way from A to B
    a_left = None if right is None or marks.edge is None else (marks.edge == "top") == right  # so A is on the left in a camera that looks at the bar
    rows = [{k: decimals(v, 3) if isinstance(v, float) else v for k, v in r.items()} for r in rows]
    return dict(rows=rows, warnings=warnings, length=marks.length, mode=frame.mode, skew=decimals(frame.skew), px_per_mm=decimals(1 / frame.scale),
                angle=decimals(frame.angle, 1), inboard={"A": "B", "B": "A"}.get(marks.outboard), a_left=a_left, a=[decimals(v, 1) for v in frame.a_px], b=[decimals(v, 1) for v in frame.b_px])


# -- the camera

def ratios(camera):
    """How many µm of the fine stage one mm of the coarse stage is worth on this camera, for X and Y; 1 when that is not known."""
    out = {}
    for i, axis in enumerate("xy"):
        piezo, huber = camera.matrix[i][i], camera.huber_matrix[i][i] if camera.huber_matrix else 0
        out[axis] = huber / (1000 * piezo) if piezo and huber and 0.2 < abs(huber / (1000 * piezo)) < 5 else 1.0
    return out


def handedness(camera):
    (a, b), (c, d) = camera.matrix
    return 1.0 if a * d - b * c > 0 else -1.0


def total(pose, axis, ratio):
    """Where the sample is along X or Y in µm: the piezo's, and the coarse stage's as far as it counts the same."""
    return pose[f"piezo_{axis}"] + 1000 * ratio[axis] * (pose.get(f"stage_{axis}") or 0)


def reach(pose, axis, delta, limits, ratio, first):
    """Move `pose` by `delta` µm along X or Y with the stage `first`; the other one takes what does not fit. False when neither can."""
    left = delta
    for kind in (first, "stage" if first == "piezo" else "piezo"):
        key, unit = f"{kind}_{axis}", (1.0 if kind == "piezo" else 1 / (1000 * ratio[axis]))
        if pose.get(key) is None:
            continue
        low, high = limits.get(key, (-math.inf, math.inf))
        new = min(max(pose[key] + left * unit, low), high)
        left -= (new - pose[key]) / unit
        pose[key] = new
        if abs(left) < 1e-6:
            return True
    return False


def near(end, marks, camera, limits, a_pose=None, found=None):
    """The stage positions that bring an end into the camera picture: the last time the bar was found, or end A and the length.
    When nothing says which way end B lies, `candidates` has every way that fits the limits."""
    ratio = ratios(camera)
    if end == "A":
        if not found:
            return dict(pose=None, why="Finch has not found this bar before. Bring corner A into the camera picture with the arrows, then click it")
        return dict(pose=known(found["a"]), why="Where corner A was last time")
    a = known(a_pose)
    if not all(finite(a.get(f"piezo_{k}")) for k in "xy"):
        raise Refused("Click corner A first")
    if found:
        step = {k: found["b"][k] - found["a"][k] for k in AXES if finite(found["a"].get(k)) and finite(found["b"].get(k)) and k in a}
        return dict(pose={**a, **{k: a[k] + v for k, v in step.items()}}, why="Where corner B was last time, from corner A")
    candidates, a_left = [], solve(marks)["a_left"]
    for sign in (1, -1):
        pose, go = dict(a), sign * marks.length * 1000
        side = "right" if -camera.matrix[0][0] * go > 0 else "left"
        if a_left is not None and side != ("right" if a_left else "left"):
            continue  # the photo says which side of A the other corner is on in the picture
        if reach(pose, "x", go, limits, ratios(camera), "stage" if abs(go) > BIG_STEP else "piezo"):
            candidates.append(dict(pose=pose, side=side))
    if not candidates:
        raise Refused("The stages cannot reach so far from corner A. Check the length of the bar, or bring corner B into the picture yourself")
    if len(candidates) == 1:
        return dict(pose=candidates[0]["pose"], why=f"B is to the {candidates[0]['side']} of A in the picture")
    return dict(pose=None, candidates=candidates, why="Corner B is to the left or to the right of corner A in the picture. Which?")


def plan(marks, a_pose, b_pose, camera, limits, shift=None, earlier=None, looked=None):
    """Positions for every named sample from the two clicks, and how well the clicks agree with the photo.
    `problems` stop the fill, `notes` say how good it is; a row that no stage can reach says why.
    `looked` is {id, pose}: where somebody clicked the middle of that sample when the stage was at its place; the answer says by how much it was off."""
    solved, problems, notes = solve(marks), [], []
    a, b, ratio, length = known(a_pose), known(b_pose), ratios(camera), marks.length
    if not all(finite(p.get(f"piezo_{k}")) for p in (a, b) for k in "xy"):
        raise Refused("Click both corners on the camera picture first")
    d = numpy.array([total(b, "x", ratio) - total(a, "x", ratio), total(b, "y", ratio) - total(a, "y", ratio)])
    measured = math.hypot(*d) / 1000
    if measured < 1:
        raise Refused("The two clicks are at the same place. Click corner A, move to corner B, and click that")
    u = d / math.hypot(*d)
    tilt = math.degrees(math.atan2(d[1], d[0]))
    tilt -= 180 * round(tilt / 180)
    diff = measured - length
    agree = dict(length=decimals(measured, 2), typed=length, difference=decimals(diff, 2), percent=decimals(100 * diff / length, 2), tilt=decimals(tilt, 2))
    if abs(diff) > LENGTH_REFUSE * length:
        problems.append(f"The ends are {measured:.1f} mm apart on the stage, but the bar is {length:g} mm long ({100 * diff / length:+.1f}%). "
                        "Was the wrong bar or the wrong corner clicked, or is the length wrong?")
    elif abs(diff) > max(0.5, LENGTH_CHECK * length):
        notes.append(f"The length is off by {diff:+.1f} mm. The samples are spread over the length that was measured")
    if abs(tilt) > TILT_REFUSE:
        problems.append(f"The bar is tilted by {tilt:.1f}°, more than {TILT_REFUSE:g}°. Probably a spot other than the corner was clicked")
    elif abs(tilt) > TILT_CHECK:
        notes.append(f"The bar sits tilted by {tilt:.1f}°. The samples are placed along that line")
    if earlier:
        was_a, was_b = (numpy.array([total(known(earlier[k]), "x", ratio), total(known(earlier[k]), "y", ratio)]) for k in "ab")
        here = numpy.array([total(a, "x", ratio), total(a, "y", ratio)])
        if math.dist(here, was_b) < math.dist(here, was_a) and math.dist(here, was_a) > 5000:
            problems.append("The corners look swapped: this corner A is where corner B was found last time")
        elif math.dist(here, was_a) > 3000:
            notes.append(f"Corner A is {math.dist(here, was_a) / 1000:.1f} mm from where it was found last time")
    seen_left = -numpy.array(camera.matrix) @ d
    if solved["a_left"] is not None and abs(seen_left[0]) > abs(seen_left[1]) and (seen_left[0] > 0) != solved["a_left"]:
        problems.append(f"The photo says that A is on the {'left' if solved['a_left'] else 'right'} in the camera picture, but the clicks put it on the {'right' if solved['a_left'] else 'left'}. "
                        "The corners are swapped, or the bar is upside down, or they are not on the edge that the photo says")
    across = handedness(camera) * numpy.array([u[1], -u[0]])
    rows = []
    for r in solved["rows"]:
        if not r["name"]:
            continue
        f = r["s"] / length
        pose = {k: a[k] + (f * (b[k] - a[k]) if k in b else 0) for k in a}
        ok = (reach(pose, "x", r["t"] * 1000 * across[0], limits, ratio, "piezo") and reach(pose, "y", r["t"] * 1000 * across[1], limits, ratio, "piezo")
              and (not shift or reach(pose, "x", shift[0], limits, ratio, "piezo") and reach(pose, "y", shift[1], limits, ratio, "piezo")))
        pose = {k: round(v, 3) for k, v in pose.items()}
        why = beyond(pose, list(pose), limits) or ("" if ok else "No stage can go so far across the bar")
        rows.append(dict(id=r["id"], name=r["name"], s=r["s"], t=r["t"], width=r["width"], pose=pose, ok=not why, why=why))
    seen = None
    if looked and (row := next((r for r in rows if r["id"] == looked["id"]), None)):
        there = known(looked["pose"])
        dx, dy = (total(there, k, ratio) - total(row["pose"], k, ratio) for k in "xy")
        seen = dict(name=row["name"], dx=decimals(dx, 1), dy=decimals(dy, 1), shift=[decimals(dx + (shift or (0, 0))[0], 1), decimals(dy + (shift or (0, 0))[1], 1)])
    return dict(rows=rows, ok=not problems and bool(rows), problems=problems, notes=notes, agree=agree, check=middle(rows, length), shift=shift, looked=seen,
                limits_known=all(k in limits for k in ("piezo_x", "piezo_y")), warnings=solved["warnings"])


def middle(rows, length):
    """The sample to look at: from the middle half, the one whose mirror image along the bar is farthest from any sample, so that swapped ends show."""
    good = [r for r in rows if r["ok"]]
    pool = [r for r in good if 0.25 * length <= r["s"] <= 0.75 * length] or good
    if not pool:
        return None
    gap = lambda r: min((abs(length - r["s"] - o["s"]) for o in good if o is not r), default=0.0)  # noqa: E731
    return max(pool, key=lambda r: (round(gap(r), 1), -abs(r["s"] - length / 2)))["id"]


# -- the store

class Photos:
    """One photo for each bar, with the marks made on it, in Redis beside the samples under a prefix of their own."""

    def __init__(self, client):
        self.client = client

    def close(self):
        self.client.close()

    def key(self, holder, part):
        return f"{PREFIX}bar:{holder}:{part}"

    def read(self, key):
        raw = self.client.get(key)
        return json.loads(raw) if raw else None

    def write(self, key, value):
        self.client.set(key, json.dumps(value, allow_nan=False))

    def info(self, holder):
        meta = self.read(self.key(holder, "meta"))
        return dict(has=bool(meta), meta=meta, marks=self.read(self.key(holder, "marks")), found=self.read(self.key(holder, "found")), kinds=self.kinds())

    def image(self, holder):
        raw, meta = self.client.get(self.key(holder, "image")), self.read(self.key(holder, "meta"))
        if not raw or not meta:
            raise Refused("This bar has no photo")
        return raw, meta["mime"]

    def put_image(self, holder, data):
        from PIL import Image, UnidentifiedImageError
        try:
            raw = base64.b64decode(data, validate=True)
        except ValueError:
            raise Refused("The photo did not arrive whole. Choose it again") from None
        if len(raw) > MAX_BYTES:
            raise Refused(f"The photo is {len(raw) / 1e6:.1f} MB; at most {MAX_BYTES / 1e6:g} MB are kept. Choose a smaller one")
        if raw[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1", b"ftypheif"):
            raise Refused("This is a HEIC photo, which Finch cannot read. On the phone, set the camera to “Most compatible”, or send it as JPEG, then choose it again")
        try:
            image = Image.open(BytesIO(raw))
            image.verify()
        except (UnidentifiedImageError, OSError, SyntaxError):
            raise Refused("This is not a JPEG or PNG picture") from None
        if image.format not in ("JPEG", "PNG"):
            raise Refused(f"Only JPEG and PNG photos are kept, not {image.format}")
        if max(image.size) > LARGEST:
            raise Refused(f"The photo is {image.size[0]}×{image.size[1]} pixels; at most {LARGEST} on the long side are kept")
        kept = self.read(PREFIX + "index") or []
        if holder not in kept and len(kept) >= MOST_PHOTOS:
            raise Refused(f"Photos of {MOST_PHOTOS} bars are kept. Remove one that is not needed any more first")
        self.write(PREFIX + "index", [*[h for h in kept if h != holder], holder])
        self.client.set(self.key(holder, "image"), raw)
        meta = dict(size=list(image.size), bytes=len(raw), mime=Image.MIME[image.format], at=time.time())
        self.write(self.key(holder, "meta"), meta)
        self.client.delete(self.key(holder, "marks"))
        return meta

    def put_marks(self, holder, marks):
        if self.client.get(self.key(holder, "meta")) is None:
            raise Refused("Choose a photo first")
        self.write(self.key(holder, "marks"), marks.model_dump(mode="json"))
        if marks.kind and marks.length:
            kinds = [k for k in self.kinds() if k["name"].casefold() != marks.kind.casefold()]
            self.write(PREFIX + "kinds", [dict(name=marks.kind, length=marks.length, width=marks.width), *kinds][:MOST_KINDS])

    def kinds(self):
        return self.read(PREFIX + "kinds") or []

    def remove(self, holder):
        for part in ("image", "meta", "marks", "found"):
            self.client.delete(self.key(holder, part))
        self.write(PREFIX + "index", [h for h in self.read(PREFIX + "index") or [] if h != holder])

    def put_found(self, holder, a, b):
        self.write(self.key(holder, "found"), dict(a=known(a), b=known(b), at=time.time()))
