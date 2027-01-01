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
ROW_GAP = 2.0  # mm across the bar: the least gap between two rows of marks
STRAY_MIN, STRAY_MARKS = 1.5, 4  # mm: a mark must be at least this far out of line, among at least this many marks, before it is pointed out

Number = Annotated[float, Field(allow_inf_nan=False, ge=-1e7, le=1e7)]
Point = tuple[Number, Number]


class Spec(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Mark(Spec):
    id: Annotated[str, StringConstraints(max_length=40)]
    name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=128)] = ""
    c: Point  # centre in the photo, pixels
    e: tuple[Point, Point] | None = None  # the two ends of a dragged width
    kept_at: Point | None = None  # where the mark was when somebody said that it is right although it is out of line; moving it asks again


class Marks(Spec):
    model_config = ConfigDict(extra="ignore")  # older marks carried an edge and an outboard end; nothing reads them any more
    length: Annotated[float, Field(gt=0, le=2000, allow_inf_nan=False)] | None = None
    width: Annotated[float, Field(gt=0, le=500, allow_inf_nan=False)] | None = None
    kind: Annotated[str, StringConstraints(strip_whitespace=True, max_length=64)] = ""
    mirrored: bool = False
    a: Point | None = None  # a corner of the bar, and b the corner at its other end on the same long edge; which edge or end does not matter
    b: Point | None = None
    corners: list[Point] = Field([], max_length=2)  # the other corner at each end, to straighten a photo taken at an angle
    names: list[Annotated[str, StringConstraints(strip_whitespace=True, max_length=128)]] = Field([], max_length=400)  # the list of names, in the order of the bar
    absent: list[Annotated[str, StringConstraints(strip_whitespace=True, max_length=128)]] = Field([], max_length=400)  # names with no film on this bar
    names_ok: bool = False  # somebody compared the names with the writing on the photo
    samples: list[Mark] = Field([], max_length=400)


class Camera(Spec):
    """The calibration of the camera as the page has it: pixels for a step of the stage."""
    matrix: tuple[tuple[Number, Number], tuple[Number, Number]]
    huber_matrix: tuple[tuple[Number, Number], tuple[Number, Number]] | None = None


def plain(exc):
    """The first thing wrong in a set of marks, in words for the person who made them."""
    first = exc.errors()[0]
    field = str(first["loc"][-1] if first["loc"] else "")
    what = dict(length="The length of the bar", width="The width of the bar", kind="The kind of bar").get(field, "A value in the marks")
    limit = (first.get("ctx") or {}).get("le") or (first.get("ctx") or {}).get("lt")
    if first["type"] in ("less_than_equal", "less_than") and limit:
        return f"{what} can be at most {limit:g} mm" if field in ("length", "width") else f"{what} is too large"
    if first["type"] in ("greater_than", "greater_than_equal"):
        return f"{what} must be more than 0" + (" mm" if field in ("length", "width") else "")
    if first["type"] == "string_too_long":
        return f"{what} is too long"
    if first["type"].startswith("too_long"):
        return "There are too many marks or names"
    return f"{what} cannot be used: {first['msg'].lower()}"


def decimals(value, digits=3):
    return None if value is None else round(float(value), digits)


def known(pose):
    return {k: float(v) for k, v in (pose or {}).items() if k in POSE and finite(v)}


# -- the photo

def median(values):
    values = sorted(values)
    half = len(values) // 2
    return values[half] if len(values) % 2 else (values[half - 1] + values[half]) / 2


def across_rows(rows):
    """The marks in one row, or in two when they form two clear rows (a gap across the bar of 2 mm or more that is more than twice any other,
    with at least two marks on each side). A lone mark beside the others is not a row. When it is unclear, one row: that asks less."""
    ordered = sorted(rows, key=lambda r: r["t"])
    gaps = [b["t"] - a["t"] for a, b in zip(ordered, ordered[1:])]
    if len(gaps) < 3:
        return [rows]
    cut = max(range(len(gaps)), key=gaps.__getitem__)
    others = sorted(gaps[:cut] + gaps[cut + 1:])
    if gaps[cut] >= ROW_GAP and gaps[cut] > 2 * others[-1] and 2 <= cut + 1 <= len(ordered) - 2:
        return [ordered[:cut + 1], ordered[cut + 1:]]
    return [rows]


def strays(rows):
    """The marks that stand far out of line with the others, for the person to say whether they are right. Each row of marks (one, or two when two rows
    are marked on purpose) is judged alone, with robust numbers (the median, not the mean, so one bad mark does not hide itself):
    across the bar, a mark is a stray when it is more than 1.5 mm, and more than four times the usual scatter, from the line the others make;
    along the bar, with at least five marks, a mark with two neighbours on each side is a stray when it is more than 1.5 mm and a quarter of the usual spacing off the middle of its
    two neighbours, and its neighbours are off by much less than it (a missing film moves both neighbours alike, and is not a stray).
    Fewer than four marks in a row, or a doubtful case, give nothing. Each is {id, name, kind: across|along, mm, text}, the largest first."""
    found = {}
    for row in across_rows([r for r in rows if r.get("t") is not None]):
        if len(row) < STRAY_MARKS:
            continue
        row = sorted(row, key=lambda r: r["s"])
        s, t = numpy.array([r["s"] for r in row]), numpy.array([r["t"] for r in row])
        ds = s[:, None] - s[None, :]
        with numpy.errstate(divide="ignore", invalid="ignore"):
            slopes = (t[:, None] - t[None, :]) / ds
        slope = median([median([v for j, v in enumerate(line) if j != i and numpy.isfinite(v)] or [0.0]) for i, line in enumerate(slopes)])
        resid = t - slope * s
        resid = resid - median(resid)
        limit = max(STRAY_MIN, 4 * 1.4826 * median(abs(resid)))
        for r, v in zip(row, resid):
            if abs(v) > limit:
                found[r["id"]] = dict(id=r["id"], name=r["name"], kind="across", mm=float(abs(v)), text=f"{r['name'] or 'A mark without a name'} is {abs(v):.1f} mm beside the row")
        if len(row) >= STRAY_MARKS + 1:
            usual = median([b - a for a, b in zip(s, s[1:])])
            middle = [None] + [s[i] - (s[i - 1] + s[i + 1]) / 2 for i in range(1, len(s) - 1)] + [None]
            for i in range(2, len(row) - 2):
                d, beside = abs(middle[i]), max(abs(middle[i - 1]), abs(middle[i + 1]))
                if row[i]["id"] not in found and d > max(STRAY_MIN, usual / 4) and d > 1.6 * beside:
                    found[row[i]["id"]] = dict(id=row[i]["id"], name=row[i]["name"], kind="along", mm=float(d),
                                               text=f"{row[i]['name'] or 'A mark without a name'} is {d:.1f} mm off its place along the bar (the films are usually {usual:.0f} mm apart)")
    return sorted(found.values(), key=lambda x: -x["mm"])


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
        self.aspect = None
        if len(marks.corners) == 1 and marks.width:  # one more corner shows whether the photo is slanted, but does not straighten it
            near_a = math.dist(marks.corners[0], marks.a) < math.dist(marks.corners[0], marks.b)
            across = math.dist(marks.corners[0], marks.a if near_a else marks.b) * self.scale
            self.aspect = across / marks.width
        elif len(marks.corners) == 2:
            if not marks.width:
                raise ValueError("Straightening needs the width of the bar")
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
    out = strays(rows)
    kept = {m.id for m in marks.samples if m.kept_at is not None and math.dist(m.kept_at, m.c) < 1e-6}
    out = [dict(x, kept=x["id"] in kept) for x in out]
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
    if frame.aspect and abs(frame.aspect - 1) > 0.04:
        warnings.append(f"The width of the bar looks {100 * abs(frame.aspect - 1):.0f}% {'smaller' if frame.aspect < 1 else 'larger'} than its length says: the photo looks slanted, or the width is wrong. Click the other two corners")
    elif marks.a and marks.b and not marks.corners and rows:
        warnings.append("If the photo was not taken straight from above, add the other two corners")
    across = frame.side and frame.side * frame.flip or (sum(r["t"] for r in rows) / len(rows) if rows else 0)
    right = across < -0.5 if abs(across) > 0.5 else None  # the body of the bar is on the right of the way from A to B
    rows = [{k: decimals(v, 3) if isinstance(v, float) else v for k, v in r.items()} for r in rows]
    return dict(rows=rows, warnings=warnings, strays=out, length=marks.length, mode=frame.mode, skew=decimals(frame.skew), px_per_mm=decimals(1 / frame.scale),
                angle=decimals(frame.angle, 1), body_right=right, aspect=decimals(frame.aspect), a=[decimals(v, 1) for v in frame.a_px], b=[decimals(v, 1) for v in frame.b_px])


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


def corner_order(p, q, camera, ratio):
    """The two clicked corners as (left, right) as the camera picture shows them."""
    d = numpy.array([total(q, "x", ratio) - total(p, "x", ratio), total(q, "y", ratio) - total(p, "y", ratio)])
    return (p, q) if (-numpy.array(camera.matrix) @ d)[0] >= 0 else (q, p)


def near(which, marks, camera, limits, first=None, found=None):
    """The stage positions that bring one end of the bar into the camera picture. `first` is where the left end of the last find was; `other`
    goes from the corner already clicked to the other end, the way the last find went or, without one, by the length of the bar. When nothing
    says which way the other end lies, `candidates` has every way that fits the limits."""
    ratio = ratios(camera)
    if which == "first":
        if not found:
            return dict(pose=None, why="Finch has not found this bar before. Bring one end of the bar into the camera picture with the arrows, then click its top corner")
        return dict(pose=known(found["l"]), why="Where the left end was last time")
    p = known(first)
    if not all(finite(p.get(f"piezo_{k}")) for k in "xy"):
        raise Refused("Click the first corner first")
    if found:
        here = numpy.array([total(p, "x", ratio), total(p, "y", ratio)])
        l, r = (numpy.array([total(found[k], "x", ratio), total(found[k], "y", ratio)]) for k in "lr")
        a, b = (found["l"], found["r"]) if math.dist(here, l) <= math.dist(here, r) else (found["r"], found["l"])
        step = {k: b[k] - a[k] for k in AXES if finite(a.get(k)) and finite(b.get(k)) and k in p}
        return dict(pose={**p, **{k: p[k] + v for k, v in step.items()}}, why="The other end, where it was last time")
    candidates = []
    for sign in (1, -1):
        pose, go = dict(p), sign * marks.length * 1000
        if reach(pose, "x", go, limits, ratio, "stage" if abs(go) > BIG_STEP else "piezo"):
            candidates.append(dict(pose=pose, side="right" if -camera.matrix[0][0] * go > 0 else "left"))
    if not candidates:
        raise Refused("The stages cannot reach so far from this corner. Check the length of the bar, or bring the other end into the picture yourself")
    if len(candidates) == 1:
        return dict(pose=candidates[0]["pose"], why=f"The other end is {marks.length:g} mm to the {candidates[0]['side']} of this corner, the length you gave")
    return dict(pose=None, candidates=candidates, why=f"The other end is {marks.length:g} mm away, the length you gave. To the left or to the right of this corner in the picture?")


def spread_of(rows, key="s"):
    values = sorted(r[key] for r in rows)
    gaps = sorted(b - a for a, b in zip(values, values[1:]))
    return gaps[len(gaps) // 2] if gaps else None


def far_apart(rows):
    """The first, the middle and the last sample along the bar, whose places say most about the whole bar."""
    good = sorted((r for r in rows if r["ok"]), key=lambda r: r["s"])
    if len(good) < 3:
        return [r["id"] for r in good]
    middle = min(good[1:-1], key=lambda r: abs(r["s"] - (good[0]["s"] + good[-1]["s"]) / 2))
    return [good[0]["id"], middle["id"], good[-1]["id"]]


def judge(rows, looked, ratio, length, camera):
    """What the looks at some samples say. Each `looked` is {id, answer: yes|click|other, pose, name}: under the mark, clicked where it is (pose), or another
    film is there (name, or none). Returns the errors found in mm, the fit to apply (µm as functions of the place along the bar), and in words the likely cause."""
    by = {r["id"]: r for r in rows}
    seen, offsets, other, pitch = [], [], [], spread_of(rows)
    for item in looked or []:
        r = by.get(item.get("id"))
        if not r:
            continue
        if item.get("answer") == "click" and item.get("pose"):
            there = known(item["pose"])
            dx, dy = (total(there, k, ratio) - total(r["base"], k, ratio) for k in "xy")
            offsets.append((r["f"], dx, dy, r["name"]))
            seen.append(dict(id=r["id"], name=r["name"], answer="click", dx=decimals(dx / 1000, 2), dy=decimals(dy / 1000, 2), off=decimals(math.hypot(dx, dy) / 1000, 2)))
        elif item.get("answer") == "other":
            true = by.get(next((x["id"] for x in rows if x["name"] == item.get("name")), None))
            other.append((r, true))
            seen.append(dict(id=r["id"], name=r["name"], answer="other", under=item.get("name") or None))
        else:
            seen.append(dict(id=r["id"], name=r["name"], answer="yes"))
    out = dict(seen=seen, fit=None, cause="", suggest_flip=False, summary="", error=None)
    if other:
        mirror = [true is not None and abs(true["s"] - (length - r["s"])) <= 0.4 * (pitch or length) for r, true in other]
        if all(mirror):
            out.update(suggest_flip=True, cause="The films stand in the opposite order from the photo: the bar is probably turned the other way round")
        else:
            out.update(cause="A film that is not the one in the photo is under the mark: probably another bar, or the length is wrong")
        out["summary"] = "Another film is under the mark"
        return out
    if offsets:
        f, dx, dy = (numpy.array([o[i] for o in offsets]) for i in (0, 1, 2))
        degree = 1 if len(offsets) > 1 and numpy.ptp(f) > 0.2 else 0
        fit = [numpy.polyfit(f, v, degree) if degree else [float(v.mean())] for v in (dx, dy)]
        out["fit"] = [[float(c) for c in cs] for cs in fit]
        off = numpy.hypot(dx, dy) / 1000
        out["error"] = float(off.max())
        out["summary"] = (f"The {len(off)} films were " + ", ".join(f"{v:.1f}" for v in off[:-1]) + f" and {off[-1]:.1f} mm off") if len(off) > 1 else f"The film was {off[0]:.1f} mm off"
        step = pitch or 8.0
        if off.max() > 0.6 * step:
            out["cause"] = "Several millimetres off, about as far as the films are apart: probably another bar than the photo's, or a wrong length"
        elif len(offsets) >= 3:
            order = numpy.argsort(f)
            bend = abs(dx[order][1] - (dx[order][0] + dx[order][-1]) / 2) / 1000
            slope = abs(dx[order][-1] - dx[order][0]) / 1000
            if bend > 0.4 and bend > 0.5 * slope:
                out["cause"] = "The error bends in the middle: the photo is probably slanted. Click the other two corners, or take the photo straight from above. Meanwhile the places follow a curve through the three films"
                out["fit"] = [[float(c) for c in numpy.polyfit(f, v, 2)] for v in (dx, dy)]
            elif slope > 0.4:
                out["cause"] = "The error grows along the bar: the length of the bar, or the scale of the photo, is a little off. The places are corrected by what was found"
            elif off.max() > 0.3:
                out["cause"] = "The bar sits a little differently from the corners. The places are moved by what was found"
        elif off.max() > 0.3:
            out["cause"] = "The places are moved by what was found. Look at two more films far from this one to see whether it is a shift or a drift"
    return out


def accuracy(marks, solved, verdict, checked):
    """One sentence with a number for what the fill can be trusted to, and what to do for small samples."""
    if verdict["error"] is not None and checked >= 2:
        likely = max(0.15, 0.6 * verdict["error"] + 0.1)
        basis = f"after looking at {checked} films"
    elif checked:
        likely, basis = 0.3, "from the clicks and one look"
    else:
        likely = 0.3 if marks.corners else 0.4
        basis = "not looked at" + ("" if marks.corners else "; up to 1.5 mm if the photo was taken at an angle")
    widths = [r["width"] for r in solved["rows"] if r.get("width")]
    small = min(widths) if widths else None
    text = f"Expect the places to be good to about {likely:.1f} mm ({basis})."
    if small is not None and small < 2.0 or small is None and not widths:
        text += (f" The smallest sample is {small:.1f} mm wide: look at each small one, or scan across it." if small is not None
                 else " Samples smaller than about 2 mm need a look at each one, or a short scan across it.")
    elif small is not None and likely > small / 3:
        text += f" The smallest sample is {small:.1f} mm wide: look at it first."
    return dict(likely=decimals(likely, 2), text=text)


def plan(marks, p_pose, q_pose, camera, limits, flip=False, looked=None, earlier=None):
    """Positions for every named sample from the clicks at the two ends of the bar, and how well the clicks agree with the photo.
    The camera sees the bar the right way up, so the corners clicked are the upper ones, and the left of the two is the left end. The photo only
    knows the corners A and B and the samples: `flip` says that the left end of the bar in the camera is B, as the photo names it, and the bar is
    turned half a round against the photo. `problems` stop the fill, `notes` say how good it is; a row that no stage can reach says why."""
    solved, problems, notes = solve(marks), [], []
    p, q, ratio, length = known(p_pose), known(q_pose), ratios(camera), marks.length
    if not all(finite(x.get(f"piezo_{k}")) for x in (p, q) for k in "xy"):
        raise Refused("Click both corners on the camera picture first")
    a, b = corner_order(p, q, camera, ratio)
    d = numpy.array([total(b, "x", ratio) - total(a, "x", ratio), total(b, "y", ratio) - total(a, "y", ratio)])
    measured = math.hypot(*d) / 1000
    if measured < 1:
        raise Refused("The two clicks are at the same place. Click one end of the bar, move to the other end, and click that")
    u = d / math.hypot(*d)
    tilt = math.degrees(math.atan2(d[1], d[0]))
    tilt -= 180 * round(tilt / 180)
    diff = measured - length
    agree = dict(length=decimals(measured, 2), typed=length, difference=decimals(diff, 2), percent=decimals(100 * diff / length, 2), tilt=decimals(tilt, 2))
    if abs(diff) > LENGTH_REFUSE * length:
        problems.append(f"The two ends are {measured:.1f} mm apart on the stage, but the length you gave is {length:g} mm ({100 * diff / length:+.1f}%). "
                        "Another bar, a wrong corner, or a wrong length?")
    elif abs(diff) > max(0.5, LENGTH_CHECK * length):
        notes.append(f"The two ends are {diff:+.1f} mm from the length you gave. The samples are spread over the length that was measured")
    if abs(tilt) > TILT_REFUSE:
        problems.append(f"The bar is tilted by {tilt:.1f}°, more than {TILT_REFUSE:g}°. Probably a spot other than the corner was clicked")
    elif abs(tilt) > TILT_CHECK:
        notes.append(f"The bar sits tilted by {tilt:.1f}°. The samples are placed along that line")
    if earlier:
        was = numpy.array([total(known(earlier["l"]), "x", ratio), total(known(earlier["l"]), "y", ratio)])
        here = numpy.array([total(a, "x", ratio), total(a, "y", ratio)])
        if math.dist(here, was) > 3000:
            notes.append(f"The left end is {math.dist(here, was) / 1000:.1f} mm from where it was last time")
    notes += [x["text"] + (" (you kept it as it is)" if x["kept"] else ": look at it on the photo again") for x in solved["strays"]]
    up = handedness(camera) * numpy.array([u[1], -u[0]])
    right, width = solved["body_right"], marks.width
    rows = []
    for r in solved["rows"]:
        if not r["name"]:
            continue
        f = (length - r["s"] if flip else r["s"]) / length
        top = right is not None and (right != flip)  # the corners of the photo are on the upper edge of the bar in the camera
        deep = abs(r["t"]) if top else (width - abs(r["t"]) if width else None)
        if deep is None:
            continue
        pose = {k: a[k] + (f * (b[k] - a[k]) if k in b else 0) for k in a}
        ok = reach(pose, "x", -deep * 1000 * up[0], limits, ratio, "piezo") and reach(pose, "y", -deep * 1000 * up[1], limits, ratio, "piezo")
        rows.append(dict(id=r["id"], name=r["name"], s=r["s"], t=r["t"], width=r["width"], f=f, base={k: round(v, 3) for k, v in pose.items()}, reached=ok, deep=deep))
    if solved["rows"] and not rows and right is not None:
        problems.append("The width of the bar is needed to place the samples across it: give it next to the length")
    verdict = judge(rows, looked, ratio, length, camera)
    for r in rows:
        pose = dict(r["base"])
        ok = r.pop("reached")
        if verdict["fit"]:
            fx, fy = verdict["fit"]
            ok = ok and reach(pose, "x", float(numpy.polyval(fx, r["f"])), limits, ratio, "piezo") and reach(pose, "y", float(numpy.polyval(fy, r["f"])), limits, ratio, "piezo")
        pose = {k: round(v, 3) for k, v in pose.items()}
        why = beyond(pose, list(pose), limits) or ("" if ok else "No stage can go so far across the bar")
        r.update(pose=pose, ok=not why, why=why)
    checked = sum(1 for x in verdict["seen"] if x["answer"] in ("yes", "click"))
    if any(x["answer"] == "other" for x in verdict["seen"]):
        problems.append(verdict["cause"] + ". Not filled in")
    elif verdict["cause"]:
        notes.append(verdict["cause"])
    return dict(rows=rows, ok=not problems and bool(rows), problems=problems, notes=notes, agree=agree, check_ids=far_apart(rows), checks=verdict["seen"], summary=verdict["summary"],
                cause=verdict["cause"], suggest_flip=verdict["suggest_flip"], flip=flip, checked=checked, fitted=bool(verdict["fit"]), accuracy=accuracy(marks, solved, verdict, checked),
                left=a, right=b, limits_known=all(k in limits for k in ("piezo_x", "piezo_y")), warnings=solved["warnings"])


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
        found = self.read(self.key(holder, "found"))
        return dict(has=bool(meta), meta=meta, marks=self.read(self.key(holder, "marks")), found=found if found and "l" in found else None, kinds=self.kinds())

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
        self.write(self.key(holder, "marks"), self.setup(holder))  # the marks were made on another picture; what is about the bar stays
        return meta

    def setup(self, holder):
        """What is about the bar and not about one photo of it: its kind and size, the names, the names that have no film."""
        old = self.read(self.key(holder, "marks")) or {}
        return {k: old[k] for k in ("kind", "length", "width", "names", "absent") if k in old}

    def put_marks(self, holder, marks):
        keep = marks.model_dump(mode="json")
        if self.client.get(self.key(holder, "meta")) is None:  # without a photo only what is about the bar is kept
            keep = {k: keep[k] for k in ("kind", "length", "width", "names", "absent")}
        self.write(self.key(holder, "marks"), keep)
        if marks.kind and marks.length:
            kinds = [k for k in self.kinds() if k["name"].casefold() != marks.kind.casefold()]
            self.write(PREFIX + "kinds", [dict(name=marks.kind, length=marks.length, width=marks.width), *kinds][:MOST_KINDS])

    def kinds(self):
        return self.read(PREFIX + "kinds") or []

    def remove(self, holder):
        """The photo and the marks made on it go; the kind, size and names of the bar, and where its corners were found at the camera, stay."""
        keep = self.setup(holder)
        for part in ("image", "meta", "marks"):
            self.client.delete(self.key(holder, part))
        if keep:
            self.write(self.key(holder, "marks"), keep)
        self.write(PREFIX + "index", [h for h in self.read(PREFIX + "index") or [] if h != holder])

    def put_found(self, holder, left, right, flip):
        self.write(self.key(holder, "found"), dict(l=known(left), r=known(right), flip=bool(flip), at=time.time()))
