"""A queue item in the words of someone measuring samples, instead of its plan name."""

import math

DETECTORS = {"pil2M": "SAXS", "pil900KW": "WAXS"}
MOVES = {"waxs": "WAXS arc", "energy": "energy", "attenuation": "attenuation", "oav_acquire_time": "camera exposure",
         "oav2_acquire_time": "camera exposure"}
SIMPLE = {"shopen": "Open the shutter", "shclose": "Close the shutter", "start_pump": "Pump the chamber", "start_vent": "Vent the chamber",
          "linkam_off": "Turn the heater off", "camera_snapshot": "Camera pictures", "queue_stop": "Pause the queue here",
          "move_piezo_xy": "Move the sample", "move_piezo_xz": "Move the sample", "move_huber_xy": "Move the stage", "move_huber_xz": "Move the stage"}


def span(values, unit):
    return f"{min(values):g} to {max(values):g} {unit}" if len(values) > 1 else f"{values[0]:g} {unit}"


def axis_words(axis):
    kind, values = axis.get("type"), axis.get("values") or []
    if kind == "spatial":
        counts = [len(axis[k]) for k in "xy" if axis.get(k)]
        return f"{' × '.join(map(str, counts))} spots", math.prod(counts)
    if kind == "time":
        return f"{axis['n_frames']} times", axis["n_frames"]
    if not values:
        return "", 1
    known = {"energy": ("energy", "eV"), "temperature": ("temperature", "°C"), "incidence": ("angle", "°"),
             "potential": ("potential", "V"), "rh": ("humidity", "%")}
    if kind == "energy_path":
        return f"energy {span(values, 'eV')}, each at a new spot", len(values)
    name, unit = known.get(kind) or (("WAXS arc", "°") if axis.get("device") in ("waxs", "waxs.arc") else (axis.get("name") or kind, ""))
    return f"{name} {span(values, unit)}".strip(), len(values)


def detectors(names):
    return " + ".join(DETECTORS[d] for d in names if d in DETECTORS) or ", ".join(map(str, names))


def describe(item):
    """Sample, what happens, seconds of exposure where known, and whether it takes data. Never fails: items come from anywhere."""
    try:
        return dict(dict(sample=None, sample_id=None, seconds=None, data=False, goes=False), **words(item))
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        return dict(sample=None, sample_id=None, seconds=None, data=False, goes=False, what=item.get("name") or "Unknown")


def words(item):
    name, args, kwargs = item.get("name"), item.get("args") or [], item.get("kwargs") or {}
    if name == "acquire_from_spec":
        spec = args[0] if args else kwargs["spec"]
        found = [axis_words(a) for a in spec.get("axes") or []]
        points = math.prod(n for _, n in found)
        text = ", ".join(w for w, _ in found if w)
        return dict(sample=spec.get("name"), sample_id=(spec.get("md") or {}).get("sample_id"), data=True, points=points,
                    what=f"{detectors(spec.get('detectors') or [])} · {text or 'one image'}", seconds=points * float(spec.get("exposure_s") or 0))
    if name == "load_sample":
        return dict(sample_id=args[1], what="Go to the sample", goes=True)
    if name in ("mv", "mvr"):
        device, value = str(args[0]), args[1]
        return dict(goes=device.startswith("sample_piezo_") and name == "mv", what=f"Move {MOVES.get(device, device.removeprefix('sample_').replace('_', ' '))} {'by' if name == 'mvr' else 'to'} {value:g}")
    if name == "det_exposure_time":
        return dict(what=f"Detector exposure {args[0]:g} s")
    if name == "linkam_set":
        return dict(what=f"Heater to {args[0]:g} °C at {args[1]:g} °C/min")
    if name in SIMPLE:
        return dict(what=SIMPLE[name])
    md = kwargs.get("md") or {}
    if name in ("scan", "rel_scan", "grid_scan", "rel_grid_scan") and str(args[1]).startswith("sample_piezo_"):
        axis = str(args[1])[-1].upper()
        points = args[4] * args[8] if "grid" in name else kwargs["num"]
        size = f"{args[8]} × {args[4]} spots" if "grid" in name else f"{points} spots along {axis}, {args[3] - args[2]:g} µm"
        return dict(sample=md.get("sample_name"), sample_id=md.get("sample_id"), data=True, points=points, what=f"{detectors(args[0])} · {size}")
    if args and isinstance(args[0], list):
        return dict(sample=md.get("sample_name"), sample_id=md.get("sample_id"), data=True, what=f"{detectors(args[0])} · {name.replace('_', ' ')}")
    return dict(sample=md.get("sample_name"), what=str(name).replace("_", " "))
