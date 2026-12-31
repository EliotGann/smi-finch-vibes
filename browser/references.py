"""Backgrounds connected to scans afterwards: an empty capillary, a bare substrate, a spot beside the sample.

A connection says "this scan is the background of that one", with the factor to subtract it by. It is kept with the
other results of Analysis (the cache folder, in one small file), so it survives a restart; the raw data are never written.
Whether two scans fit is judged by what they varied or held: energy, WAXS arm angle and incidence angle must agree.
"""

from datetime import datetime, timezone
import json
import os
import re
import tempfile
import threading

import numpy as np
from smi_browser.cache import cache_root

LOCK = threading.Lock()
NAME = re.compile(r"(^|[_\s-])(bkg|bg)([_\s{-]|$)|empty|blank|background|bare", re.I)
MONITORS = ("pin_diode_current2_mean_value", "xbpm3_sumX", "xbpm2_sumX", "xbpm2_sumY")
WHAT = (("energy", "Energy"), ("waxs_arc", "WAXS arc"), ("incident_angle", "Incidence angle"))


def path():
    return cache_root() / "references.json"


def read():
    """Every connection: scan unique ID to {reference, factor, made, scan, reference_name}."""
    try:
        links = json.loads(path().read_text()).get("links")
    except (OSError, ValueError, AttributeError):
        return {}
    return {u: v for u, v in (links or {}).items() if isinstance(v, dict) and isinstance(v.get("reference"), str)}


def write(links):
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=target.parent, prefix=".references-", suffix=".json", delete=False) as out:
        json.dump(dict(version=1, links=links), out, indent=1)
    os.replace(out.name, target)


def backgrounds(links):
    """Reference unique ID to the scans it is the background of."""
    out = {}
    for uid, link in links.items():
        out.setdefault(link["reference"], []).append(uid)
    return out


def positive(factor):
    factor = float(factor)
    if not np.isfinite(factor) or factor <= 0:
        raise ValueError("The factor must be a positive number")
    return factor


def connect(uids, reference, factor, names):
    """Make `reference` the background of each of `uids`. `names` gives each scan's words, kept to name them later."""
    if reference in uids:
        raise ValueError("A scan cannot be its own background")
    factor = positive(factor)
    with LOCK:
        links = read()
        if reference in links:
            raise ValueError("That scan has a background of its own: a background cannot have one")
        if any(u in backgrounds(links) for u in uids):
            raise ValueError("A scan that is the background of others cannot have a background itself")
        made = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for uid in uids:
            links[uid] = dict(reference=reference, factor=factor, made=made, scan=names.get(uid, ""), reference_name=names.get(reference, ""))
        write(links)
        return links


def disconnect(uids):
    with LOCK:
        links = read()
        for uid in uids:
            links.pop(uid, None)
        write(links)
        return links


def refactor(uid, factor):
    factor = positive(factor)
    with LOCK:
        links = read()
        if uid not in links:
            raise ValueError("This scan has no background")
        links[uid]["factor"] = factor
        write(links)
        return links


def candidates(rows, start, limit=12):
    """Scans that may be the background of the one with this start document, best first, each with its reasons: the
    run says it is a background, the same sample from Finch, a name like _bkg or empty, blank, background, the same
    project. `rows` are the scans of the same proposal."""
    found = []
    for row in rows:
        if row.get("uid") == start.get("uid"):
            continue
        reasons = []
        if row.get("background") is True:
            reasons.append("marked as a background")
        if start.get("sample_id") and row.get("sample_id") == start.get("sample_id"):
            reasons.append("same sample")
        if NAME.search(str(row.get("sample_name") or "")):
            reasons.append("named like a background")
        if not reasons:
            continue
        score = 2 * len(reasons) + ("marked as a background" in reasons)
        if start.get("project_name") and row.get("project") == start.get("project_name"):
            reasons.append("same project")
            score += .5
        found.append(dict(uid=row["uid"], scan_id=row.get("scan_id"), name=row.get("sample_name") or "", reasons=reasons,
                          score=score, near=abs((row.get("scan_id") or 0) - (start.get("scan_id") or 0))))
    found.sort(key=lambda c: (-c["score"], c["near"]))
    return [{k: v for k, v in c.items() if k not in ("score", "near")} for c in found[:limit]]


def setup(table, baseline):
    """What a scan was taken at: for energy, WAXS arm angle and incidence angle the values (one if held) with the
    spread that counts as the same, from the readings of the scan, else from the baseline."""
    from smi_tiled import scan_axes

    out = {}
    for name, _ in WHAT:
        sources = next(a[3] for a in scan_axes.AXES if a[0] == name)
        for column, tolerance in sources:
            if column in table and np.isfinite(np.asarray(table[column], dtype=float)).all():
                out[name] = (scan_axes._clusters(np.asarray(table[column], dtype=float), tolerance)[1], tolerance)
                break
        else:
            for column, tolerance in sources:
                if column in baseline:
                    out[name] = ([float(baseline[column])], tolerance)
                    break
    return out


def problems(scan, reference):
    """Why the reference does not fit the scan, in words: an empty list if it fits. Both are `setup` results."""
    from smi_tiled import scan_axes

    found, unit = [], {a[0]: a[2] for a in scan_axes.AXES}
    for name, label in WHAT:
        if name not in scan:
            continue
        values, tolerance = scan[name]
        if name not in reference:
            found.append(f"{label} is known for the scan but not for the background")
            continue
        there = np.asarray(reference[name][0])
        lacking = [v for v in values if np.min(abs(there - v)) > max(tolerance, reference[name][1])]
        if lacking:
            def fmt(vs):
                return ", ".join(scan_axes.number(v, unit[name]) for v in vs[:4]) + (" …" if len(vs) > 4 else "")
            found.append(f"{label}: the scan has {fmt(lacking)}, the background {fmt(list(there))}")
    return found


def monitor(table, baseline):
    """A reading of how much beam the scan had, with its name: the mean of a monitor of the scan, else the ring
    current at the start."""
    for column in MONITORS:
        if column in table and np.isfinite(np.asarray(table[column], dtype=float)).any():
            return float(np.nanmean(np.asarray(table[column], dtype=float))), column
    if "ring_current" in baseline:
        return float(baseline["ring_current"]), "ring_current"
    return None


def suggest_factor(a, b):
    """The factor that scales the background to the beam of the scan: the ratio of their monitors, times the ratio of
    their exposure times unless one of them was taken for varying times (those are per second already). `a` and `b`
    are dicts with monitor (value, name), time (seconds or None) and per_second."""
    if not a.get("monitor") or not b.get("monitor") or a["monitor"][1] != b["monitor"][1] or b["monitor"][0] <= 0:
        return None
    factor, basis = a["monitor"][0] / b["monitor"][0], f"{a['monitor'][1].replace('_', ' ')} {a['monitor'][0]:.4g} / {b['monitor'][0]:.4g}"
    if not (a.get("per_second") or b.get("per_second")) and a.get("time") and b.get("time"):
        factor *= a["time"] / b["time"]
        basis += f", exposure {a['time']:g} s / {b['time']:g} s"
    return dict(factor=round(float(factor), 4), basis=basis)
