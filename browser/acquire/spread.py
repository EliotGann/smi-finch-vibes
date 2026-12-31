"""How many samples fit on a bar, and which sample goes where when a list is spread over bars. Pure: no Redis, no hardware."""

import math
import re

from .fill_bar import AXES, POSE, UNITS, beyond, finite, words

SLOT = "Slot on bar"
PLACES = 8


def natural(text):
    return [int(p) if p.isdigit() else p.casefold() for p in re.split(r"(\d+)", str(text))]


def column_of(sample, column):
    return sample.get("name") if not column else ((sample.get("md") or {}).get("columns") or {}).get(column)


def ordered(samples, by="list", column=None, descending=False, first=()):
    """The samples as they will be dealt out: as in the list, by a column (or by the names), with chosen ones to the front."""
    found = list(samples)
    if by in ("column", "name"):
        def key(s):
            value = column_of(s, column if by == "column" else None)
            if value is None or value == "":
                return (2, 0, [])
            return (0, float(value), []) if finite(value) else (1, 0, natural(value))
        present = sorted((s for s in found if key(s)[0] < 2), key=key, reverse=descending)
        found = present + [s for s in found if key(s)[0] == 2]
    front = [s for i in dict.fromkeys(first) for s in found if s["id"] == i]
    return front + [s for s in found if s["id"] not in {f["id"] for f in front}]


def fits(axis, pitch, limits, first=None, direction="auto"):
    """(how many samples one bar holds, direction) along the travel of `axis`; None if the travel is not known."""
    if not pitch or not finite(pitch) or pitch <= 0:
        raise ValueError("Enter the distance from one sample to the next")
    if axis not in (limits or {}):
        return None, direction
    low, high = limits[axis]
    if first is None:
        return math.floor((high - low) / pitch + 1e-9) + 1, direction
    if not low - 1e-9 <= first <= high + 1e-9:
        raise ValueError(f"The first sample at {first:g} {UNITS[axis.split('_')[0]]} is outside what {words(axis).lower()} can reach ({low:g} to {high:g})")
    if direction == "auto":
        direction = "down" if first - low >= high - first else "up"
    room = first - low if direction == "down" else high - first
    return math.floor(room / pitch + 1e-9) + 1, direction


def bar_names(count, prefix, taken, number=1):
    names, used = [], {t.casefold() for t in taken}
    while len(names) < count:
        name = f"{prefix} {number}".strip()
        number += 1
        if name.casefold() not in used:
            names.append(name)
    return names


def spread(samples, *, pitch, axis="stage_x", per_bar=None, prefix="Bar", number=1, taken=(), reserve="none", blank="Blank",
           first=None, direction="auto", limits=None, base=None, free_places=PLACES):
    """Bars of consecutive slots for `samples` (in the order to deal them out). A slot is a place along the bar, counted from 1 at the start end.

    With a first position (and the stages' present position as `base`) each sample also gets the position of its slot, to be confirmed.
    """
    if axis not in AXES:
        raise ValueError("Unknown axis")
    unit = UNITS[axis.split("_")[0]]
    room, direction = fits(axis, abs(pitch or 0), limits, first, direction)
    extra = 0 if reserve == "none" else 1
    if per_bar is None and room is None:
        raise ValueError("Finch cannot read how far the stages travel now. Enter how many samples go on one bar")
    if room is not None and per_bar is not None and per_bar + extra > room:
        raise ValueError(f"At most {max(room - extra, 0)} samples fit on one bar at {abs(pitch):g} {unit}")
    per = per_bar or max(room - extra, 0)
    if per < 1:
        raise ValueError(f"Not even one sample fits on a bar at {abs(pitch):g} {unit}")
    count = len(samples)
    bars = math.ceil(count / per) if count else 0
    place = first is not None and base is not None
    sign = -1 if direction == "down" else 1
    names = bar_names(bars, prefix, taken, number)
    out = []
    for n in range(bars):
        part = samples[n * per:(n + 1) * per]
        slots = [dict(sample=s) for s in part]
        if reserve != "none":
            slots.insert(0 if reserve == "first" else len(slots), dict(sample=None))
        rows = []
        for slot, entry in enumerate(slots, 1):
            s = entry["sample"]
            row = dict(slot=slot, id=s and s["id"], name=s["name"] if s else f"{blank} {names[n]}", blank=s is None)
            if place:
                pose = {k: base[k] for k in POSE if finite(base.get(k))}
                pose[axis] = round(first + sign * (slot - 1) * abs(pitch), 4)
                row.update(pose=pose, why=beyond(pose, [axis], limits))
            rows.append(row)
        out.append(dict(name=names[n], slots=rows, count=len(part)))
    problems = [next(r["why"] for b in out for r in b["slots"] if r.get("why"))] if any(r.get("why") for b in out for r in b["slots"]) else []
    return dict(
        per_bar=per, capacity=room, first=first, axis=axis, unit=unit, pitch=abs(pitch), direction=direction, reserve=reserve, bars=out, count=count,
        travel=list(limits[axis]) if axis in (limits or {}) else None, positions=count if place else 0, problems=problems,
        places=dict(free=free_places, fit=min(bars, free_places), wait=[b["name"] for b in out[free_places:]]))


def mirror(rows, slots):
    """New positions for the samples of a bar that sits the other way round: the sample of slot s is where slot `slots + 1 - s` was.

    `rows` are dicts with `id`, `slot` and `pose` (or None). Slots nobody sits in are worked out from the two placed samples farthest apart.
    """
    placed = sorted((r for r in rows if r.get("pose") and finite(r.get("slot"))), key=lambda r: r["slot"])
    if len(placed) < 2 or placed[0]["slot"] == placed[-1]["slot"]:
        return {}
    a, b = placed[0], placed[-1]
    step = {k: (b["pose"][k] - a["pose"][k]) / (b["slot"] - a["slot"]) for k in AXES if finite(a["pose"].get(k)) and finite(b["pose"].get(k))}
    last = max(slots, *(r["slot"] for r in rows if finite(r.get("slot"))))
    return {r["id"]: {**r["pose"], **{k: round(a["pose"][k] + (last + 1 - r["slot"] - a["slot"]) * step[k], 4) for k in step}} for r in placed}
