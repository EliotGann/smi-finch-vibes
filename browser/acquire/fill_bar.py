"""Positions for the samples of a bar that are not placed yet, from two that are. Pure: no Redis, no hardware."""

import math
import re

import numpy

AXES = ("piezo_x", "piezo_y", "piezo_z", "stage_x", "stage_y", "stage_z")
POSE = (*AXES, "piezo_th", "stage_theta", "stage_chi", "stage_phi")
UNITS = dict(piezo="µm", stage="mm")


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def pose_of(sample):
    pose = sample.get("refined") or sample.get("nominal") or {}
    return pose if pose.get("frame") == "lab" and finite(pose.get("piezo_x")) and finite(pose.get("piezo_y")) else None


def slot_of(sample, column):
    value = ((sample.get("md") or {}).get("columns") or {}).get(column)
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            return None
    return float(value) if finite(value) else None


def well_of(sample, column):
    """(row, column) of a well such as B12, from a column of the list or from the name (column "")."""
    text = sample.get("name") if not column else ((sample.get("md") or {}).get("columns") or {}).get(column)
    found = re.fullmatch(r"\s*([A-Pa-p])[ _-]?0*(\d{1,2})\s*", str(text or ""))
    return (ord(found[1].upper()) - 65, int(found[2]) - 1) if found and 0 < int(found[2]) <= 24 else None


def propose_plate(samples, column, limits=None):
    """Positions for the wells of a plate from at least three placed ones that are not in one line. The plate may be turned."""
    wells = {s["id"]: well_of(s, column) for s in samples}
    placed = [s for s in samples if pose_of(s) and wells[s["id"]]]
    points = numpy.array([[1.0, *wells[s["id"]]] for s in placed]).reshape(-1, 3)
    if len(placed) < 3 or numpy.linalg.matrix_rank(points) < 3:
        raise ValueError("Place three wells that are not in one line, such as three corners of the plate")
    poses = [pose_of(s) for s in placed]
    axes = [k for k in AXES if all(finite(p.get(k)) for p in poses)]
    fit, *_ = numpy.linalg.lstsq(points, numpy.array([[p[k] for k in axes] for p in poses]), rcond=None)
    off = numpy.abs(points @ fit - [[p[k] for k in axes] for p in poses])
    miss = max((off[:, i].max() * (1 if k.startswith("piezo") else 1000) for i, k in enumerate(axes)), default=0)
    first, rows = poses[0], []
    for s in samples:
        if pose_of(s):
            continue
        if not wells[s["id"]]:
            rows.append(dict(id=s["id"], name=s["name"], pose=None, ok=False, why="It has no well such as B3"))
            continue
        pose = {k: first[k] for k in POSE if finite(first.get(k))}
        pose.update({k: round(float(v), 3) for k, v in zip(axes, numpy.array([1.0, *wells[s["id"]]]) @ fit)})
        problem = beyond(pose, axes, limits)
        rows.append(dict(id=s["id"], name=s["name"], pose=pose, ok=not problem, why=problem))
    free = [r for r in rows if r["pose"]]
    pitch = {k: [round(float(fit[2][i]), 3), round(float(fit[1][i]), 3)] for i, k in enumerate(axes) if abs(fit[1:, i]).max() > (1 if k.startswith("piezo") else 0.001)}
    return dict(rows=rows, next=free[0]["id"] if free else None, step={k: 0 for k in pitch}, units={k: UNITS[k.split("_")[0]] for k in pitch}, pitch=pitch,
                miss=round(float(miss), 1), placed=len(placed), reference=placed[0]["id"], by=column or "name", limits_known=all(k in (limits or {}) for k in axes))


def words(axis):
    stage, letter = axis.split("_")
    return f"{'Fine stage' if stage == 'piezo' else 'Coarse stage'} {letter.upper()}"


def beyond(pose, axes, limits):
    out = []
    for axis in axes:
        if axis not in (limits or {}):
            continue  # the worker checks them before it moves
        low, high = limits[axis]
        if not low <= pose[axis] <= high:
            end = high if pose[axis] > high else low
            out.append(f"{words(axis)} {pose[axis]:g} {UNITS[axis.split('_')[0]]} is beyond the limit {end:g}")
    return "; ".join(out)


def propose(samples, spacing=None, slot=None, limits=None):
    """`samples` in the order of the holder. Each one without a position gets one on the line through the two placed
    samples farthest apart, counted by the number in column `slot`, or else by the order on the holder.
    `spacing` replaces axes of the step between neighbours; `limits` is {axis: (low, high)}."""
    if slot is not None and sum(bool(well_of(s, slot)) for s in samples) >= 3:
        return propose_plate(samples, slot, limits)
    places = {s["id"]: slot_of(s, slot) if slot else float(i) for i, s in enumerate(samples)}
    placed = sorted((s for s in samples if pose_of(s) and places[s["id"]] is not None), key=lambda s: places[s["id"]])
    if len(placed) < 2:
        raise ValueError("Place two samples first" + (f", and give both a number in “{slot}”" if slot else ""))
    a, b = placed[0], placed[-1]  # the farther apart, the less an error in one of them grows along the bar
    if places[a["id"]] == places[b["id"]]:
        raise ValueError(f"Two placed samples have the same number in “{slot}”")
    pa, pb, last = pose_of(a), pose_of(b), places[b["id"]]
    step = {k: (pb[k] - pa[k]) / (last - places[a["id"]]) for k in AXES if finite(pa.get(k)) and finite(pb.get(k))}
    step.update({k: v for k, v in (spacing or {}).items() if k in AXES and finite(v)})
    used = [k for k in AXES if (step.get(k) or k in (spacing or {})) and k in step and finite(pb.get(k))]
    if not used:
        raise ValueError("The two placed samples are at the same position")
    if not any(step[k] for k in used):
        return dict(rows=[], next=None, step={k: 0 for k in used}, units={k: UNITS[k.split("_")[0]] for k in used}, reference=b["id"], by=slot or "order",
                    limits_known=bool(limits), problem="The spacing is 0, so all samples would be at the same place. Enter the distance from one to the next.")
    rows = []
    for s in samples:
        if pose_of(s):
            continue
        if places[s["id"]] is None:
            rows.append(dict(id=s["id"], name=s["name"], pose=None, ok=False, why=f"It has no number in “{slot}”"))
            continue
        pose = {k: pb[k] for k in POSE if finite(pb.get(k))}
        if finite((b.get("md") or {}).get("capture_piezo_chi")):
            pose["piezo_chi"] = b["md"]["capture_piezo_chi"]
        pose.update({k: round(pb[k] + (places[s["id"]] - last) * step[k], 3) for k in used if finite(pb.get(k))})
        problem = beyond(pose, used, limits)
        rows.append(dict(id=s["id"], name=s["name"], pose=pose, ok=not problem, why=problem, place=places[s["id"]]))
    after = [r for r in rows if r.get("place") is not None and r["place"] > last] or [r for r in rows if r.get("place") is not None]
    return dict(rows=rows, next=min(after, key=lambda r: r["place"])["id"] if after else None, step={k: step[k] for k in used}, units={k: UNITS[k.split("_")[0]] for k in used},
                reference=b["id"], by=slot or "order", limits_known=all(k in (limits or {}) for k in used))
