"""A queue item in the words of someone measuring samples, instead of its plan name."""

import math

DETECTORS = {"pil2M": "SAXS", "pil900KW": "WAXS", "pin_diode": "Pin diode", "xbpm2": "Beam monitor 2", "xbpm3": "Beam monitor 3"}
AXES = {**{f"sample_piezo_{a}": (a.upper(), "µm") for a in "xyz"}, "sample_piezo_th": ("the fine stage angle", "°"), "sample_piezo_chi": ("the fine stage tilt", "°"),
        **{f"stage_{a}": (f"the coarse stage {a.upper()}", "mm") for a in "xyz"}, "stage_theta": ("the coarse stage angle", "°"),
        "stage_chi": ("the coarse stage tilt", "°"), "stage_phi": ("the coarse stage rotation", "°")}
MOVES = {"waxs": "WAXS arc", "energy": "energy", "attenuation": "attenuation", "oav_acquire_time": "camera exposure",
         "oav2_acquire_time": "camera exposure"}
SIMPLE = {"shopen": "Open the shutter", "shclose": "Close the shutter", "start_pump": "Pump the chamber", "start_vent": "Vent the chamber", "startWAXS": "Restart the WAXS detector",
          "linkam_off": "Turn the heater off", "lakeshore_off": "Turn the heater off", "camera_snapshot": "Camera pictures", "queue_stop": "The queue stops here",
          "move_piezo_xy": "Move the sample", "move_piezo_xz": "Move the sample", "move_huber_xy": "Move the stage", "move_huber_xz": "Move the stage"}


def span(values, unit):
    if len(values) < 5:
        return f"{', '.join(f'{v:g}' for v in values)} {unit}"
    return f"{min(values):g} to {max(values):g} {unit}"


def axis_words(axis):
    kind, values = axis.get("type"), axis.get("values") or []
    if kind == "spatial":
        counts = [len(axis[k]) for k in "xy" if axis.get(k)]
        return f"{' × '.join(map(str, counts))} spots", math.prod(counts)
    if kind == "time":
        return f"{axis['n_frames']} times", axis["n_frames"]
    if not values:
        return "", 1
    known = {"energy": ("energy", "eV"), "temperature": ("temperature", "°C"), "incidence": ("incidence", "°"),
             "potential": ("potential", "V"), "rh": ("humidity", "%")}
    devices = {"waxs": ("WAXS arc", "°"), "waxs.arc": ("WAXS arc", "°"), "stage.phi": ("rotation", "°")}
    name, unit = known.get(kind) or devices.get(axis.get("device")) or (axis.get("name") or kind, "")
    return f"{name} {span(values, unit)}".strip(), len(values)


def detectors(names):
    return " + ".join(DETECTORS[d] for d in names if d in DETECTORS) or ", ".join(map(str, names))


def describe(item):
    """Sample, what happens, seconds of exposure where known, and whether it takes data. Never fails: items come from anywhere."""
    try:
        return dict(dict(sample=None, sample_id=None, owner=None, seconds=None, data=False, goes=False), **words(item))
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        return dict(sample=None, sample_id=None, seconds=None, data=False, goes=False, what=item.get("name") or "Unknown")


def words(item):
    name, args, kwargs = item.get("name"), item.get("args") or [], item.get("kwargs") or {}
    if name == "acquire_from_spec":
        spec = args[0] if args else kwargs["spec"]
        found = [axis_words(a) for a in spec.get("axes") or []]
        points = math.prod(n for _, n in found)
        waits, visits = 0, 1  # what the plan waits after each move, from the outermost axis inwards
        for axis, (_, n) in zip(spec.get("axes") or [], found):
            visits *= n
            wait = axis.get("settle") or axis.get("soak") or axis.get("period") or max(0, (axis.get("every") or 0) - float(spec.get("exposure_s") or 0))
            waits += visits * float(wait)
        timed = next((a["exposures"] for a in spec.get("axes") or [] if a.get("exposures")), None)
        exposure = sum(timed) / len(timed) if timed else float(spec.get("exposure_s") or 0)
        text = ", ".join([*(w for w, _ in found if w), *(["each image at a new spot"] if spec.get("spots") and points > 1 else [])])
        return dict(sample=spec.get("name"), sample_id=(spec.get("md") or {}).get("sample_id"), owner=(spec.get("md") or {}).get("owner"), data=True, points=points, grazing=spec.get("geometry") == "reflection",
                    what=f"{detectors(spec.get('detectors') or [])} · {text or 'one image'}", seconds=points * exposure + waits, **({"again": True} if spec.get("scan_name") == "energy_scan_back" else {}))
    if name == "load_sample":
        return dict(sample_id=args[1], holder_id=args[0], what="Go to the sample", goes=True)
    if name == "align_sample":
        return dict(sample_id=args[1], holder_id=args[0], what=f"Align the surface at {args[5]:g}°", goes=True, seconds=90)
    if name == "align_samples":
        return dict(sample_ids=[f[0] for f in args[1]], holder_id=args[0], what=f"Align {len(args[1])} samples at {args[4]:g}°", goes=True, seconds=90 * len(args[1]))
    if name == "wait_for_go":
        return dict(what="Wait for Go" + (f": {args[0]}" if args and args[0] else ""), waits=True)
    if name == "exchange_holder":
        return dict(what="The sample exchanger changes the bar", seconds=180, exchange=True, holder_id=(args or [None])[0])
    if name == "move_stages":
        return dict(goes=True, what="Move to " + ", ".join(f"{k.replace('piezo_', '').replace('stage_', 'coarse ').upper() if k.startswith('piezo') else k.replace('stage_', 'coarse stage ')} {v:.6g}" for k, v in args[0].items()))
    if name in ("mv", "mvr"):
        device, value = str(args[0]), args[1]
        return dict(goes=device.startswith("sample_piezo_") and name == "mv", what=f"Move {MOVES.get(device, device.removeprefix('sample_').replace('_', ' '))} {'by' if name == 'mvr' else 'to'} {value:g}")
    if name == "det_exposure_time":
        return dict(what=f"Detector exposure {args[0]:g} s")
    if name == "lakeshore_set":
        return dict(what=f"Heater to {args[0]:g} °C")
    if name == "linkam_set":
        return dict(what=f"Heater to {args[0]:g} °C at {args[1]:g} °C/min")
    if name in SIMPLE:
        return dict(what=SIMPLE[name])
    md = kwargs.get("md") or {}
    if name in ("scan", "rel_scan") and "num" in kwargs and isinstance(args[1], str):
        motor, points = args[1], kwargs["num"]
        axis, unit = AXES.get(motor) or (motor.replace("_", " "), "")
        size = f"{points} spots along {axis}, {args[3] - args[2]:g} {unit}".rstrip()
        if md.get("purpose") == "alignment" or motor not in AXES or "°" in unit:
            size = f"scan of {axis}, {points} points over {args[3] - args[2]:g} {unit}".rstrip()
        return dict(sample=md.get("sample_name"), sample_id=md.get("sample_id"), data=True, points=points, what=f"{detectors(args[0])} · {size}")
    if name in ("grid_scan", "rel_grid_scan") and str(args[1]).startswith("sample_piezo_"):
        points, size = args[4] * args[8], f"{args[8]} × {args[4]} spots"
        return dict(sample=md.get("sample_name"), sample_id=md.get("sample_id"), data=True, points=points, what=f"{detectors(args[0])} · {size}")
    if args and isinstance(args[0], list):
        return dict(sample=md.get("sample_name"), sample_id=md.get("sample_id"), data=True, what=f"{detectors(args[0])} · {name.replace('_', ' ')}")
    return dict(sample=md.get("sample_name"), what=str(name).replace("_", " "))
