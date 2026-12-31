"""The scan recipe behind the Experiment page: what can change, in what order, and the queue item.

The worker side is ``acquire_from_spec`` in smi-plans, which owns the plans. This module only
describes choices and writes that plan's argument. Adapted from smi-acquire (BSD-3-Clause).
"""

from dataclasses import dataclass, field
import math

FAST, MEDIUM, SLOW = range(3)

# Moving waxs.arc alone leaves the beamstop behind, so the direct beam could reach the detector.
# The worker's waxs moves both and records the same readings.
COORDINATED = {"waxs.arc": "waxs"}

# The spellings are those of the beamline profile.
ALIGNMENT_ROUTINES = [
    "alignement_gisaxs_hex", "alignement_gisaxs_hex_short", "alignement_gisaxs_hex_roughsample",
    "alignment_gisaxs", "alignement_gisaxs_short", "alignement_gisaxs_rough", "alignement_gisaxs_doblestack",
    "alignement_gisaxs_multisample", "quickalign_gisaxs", "fast_align",
]
DETECTORS = dict(both=["pil2M", "pil900KW"], saxs=["pil2M"], waxs=["pil900KW"])
# The arc angle belongs to SAXS too: below 15° the WAXS detector shadows it, which the reduction masks.
READS = dict(both=["energy", "waxs", "xbpm2", "xbpm3", "pin_diode"], saxs=["energy", "waxs", "xbpm2", "xbpm3", "pin_diode"],
             waxs=["energy", "waxs", "xbpm2", "xbpm3"])
NAME_TAGS = [("temperature", "Tramp"), ("energy", "NEXAFS"), ("time", "kinetics"), ("spatial", "map")]


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    kind: str  # float, int, bool, floatlist or text
    default: object
    help: str = ""


@dataclass(frozen=True)
class Kind:
    label: str
    speed: int
    description: str
    fields: tuple
    extra: dict = field(default_factory=dict)  # defaults that have their own editor

    def defaults(self):
        return {**{f.key: list(f.default) if isinstance(f.default, list) else f.default for f in self.fields},
                **{k: {n: list(v) for n, v in value.items()} for k, value in self.extra.items()}}


# To offer another kind of scan axis: add it here and, if its points are not ``values``, in ``wire``.
KINDS = {
    "energy": Kind("Energy sweep (NEXAFS / edge)", MEDIUM,
        "Scan DCM energy across an absorption edge; optional beam re-seek on flux drop.", (
            Field("settle", "Settle after move (s)", "float", 2.0),
            Field("flux_reseek", "Re-seek beam if I0 drops", "bool", False)),
        dict(grid=dict(boundaries=[2470.0, 2472.0, 2476.0, 2530.0], steps=[1.0, 0.25, 5.0]))),
    "temperature": Kind("Temperature ramp", SLOW,
        "Step a heater through setpoints, equilibrating at each (slow → outermost).", (
            Field("values", "Setpoints (degC)", "floatlist", [30, 60, 90]),
            Field("soak", "Soak at each (s)", "float", 120.0),
            Field("first_soak", "First-point soak (s)", "float", 300.0))),
    "incidence": Kind("Grazing incidence angle", MEDIUM,
        "Visit th0 + each incident angle (grazing geometry).", (
            Field("values", "Incident angles (deg, rel. to aligned 0)", "floatlist", [0.1, 0.2]),)),
    "motor": Kind("Generic motor (arc / stage.φ / …)", FAST,
        "Step any single motor through a list of positions.", (
            Field("name", "Axis label", "text", "arc"),
            Field("device", "Device (registry name)", "text", "waxs.arc",
                  "The WAXS arc is waxs.arc (NOT waxs). Other motors: stage.phi, piezo.x …"),
            Field("values", "Positions", "floatlist", [0, 20]),
            Field("speed", "Slowness (0 fast … 2 slow)", "int", SLOW))),
    "spatial": Kind("Spatial sampling (spot / line / grid)", FAST,
        "Fresh x/y locations — a single spot, a line, or a raster grid (innermost).", (
            Field("x", "X positions", "floatlist", [0, 30, 60, 90, 120]),
            Field("y", "Y positions (blank = none)", "floatlist", []),
            Field("snake", "Snake the inner axis", "bool", True),
            Field("motor_object", "Stage", "text", "piezo"))),
    "potential": Kind("Applied potential (e-chem)", MEDIUM,
        "Step a potentiostat through voltages, equilibrating at each.", (
            Field("values", "Potentials (V)", "floatlist", [0, 0.4, 0.8]),
            Field("equilibration", "Equilibrate (s)", "float", 5.0))),
    "rh": Kind("Relative humidity (SVA)", SLOW,
        "Step relative-humidity setpoints (slow equilibration → outer).", (
            Field("values", "Relative humidity setpoints (%)", "floatlist", [30, 50, 70]),)),
    "time": Kind("Time series (kinetics)", FAST,
        "Repeat N frames at a fixed period (innermost).", (
            Field("n_frames", "Number of frames", "int", 20),
            Field("period", "Period between frames (s)", "float", 10.0))),
    "manual": Kind("Manual / user-driven step", SLOW,
        "Prompt the operator at each point (hand-set condition, sample swap).", (
            Field("name", "Axis label", "text", "temp_manual"),
            Field("prompt", "Prompt shown each point", "text", "Dial the hot stage to"),
            Field("values", "Values to step through", "floatlist", [35, 50, 65]))),
}


def energy_points(grid):
    """Regions between boundaries, each with its own step, and the last boundary: people type it to measure there."""
    points = {round(grid["boundaries"][-1], 6)}
    for low, high, step in zip(grid["boundaries"], grid["boundaries"][1:], grid["steps"]):
        count = math.floor((high - low) / step + 1e-9) + 1
        points.update(p for i in range(count) if (p := round(low + i * step, 6)) < high - 1e-9)
    return sorted(points)


@dataclass
class Axis:
    type: str
    params: dict

    @property
    def points(self):
        points = energy_points(self.params["grid"]) if self.type == "energy" else list(self.params.get("values", []))
        return points + points[::-1] if self.params.get("updown") else points

    @property
    def count(self):
        if self.type == "spatial":
            return max(1, len(self.params["x"])) * max(1, len(self.params["y"]))
        return max(1, int(self.params["n_frames"]) if self.type == "time" else len(self.points))

    @property
    def speed(self):
        return int(self.params["speed"]) if self.type == "motor" else KINDS[self.type].speed

    @property
    def label(self):
        return f"{self.type}:{self.params['name']}" if self.type in ("motor", "manual") else self.type

    def wire(self):
        """This axis as acquire_from_spec reads it."""
        p, out = self.params, {"type": self.type}
        if self.type == "spatial":
            out.update({k: list(p[k]) for k in "xy" if p[k]})
        elif self.type == "time":
            out.update(n_frames=int(p["n_frames"]), period=p["period"], **({"every": p["every"]} if p.get("every") else {}))
        else:
            out["values"] = self.points
        for key in ("name", "device", "prompt", "settle", "soak", "first_soak", "equilibration", "snake", "heater"):
            if key in p:
                out[key] = p[key]
        if self.type == "motor":
            out.update(speed=self.speed, device=COORDINATED.get(p["device"], p["device"]))
        if p.get("flux_reseek"):
            out["flux_threshold"] = 50
        return out


def events(axes):
    return math.prod(axis.count for axis in axes)


def order_warnings(axes):
    """Name every slow axis that sits inside a faster one, and how often it would move."""
    return [f"slow axis '{inner.label}' is nested inside faster axis '{outer.label}' — it will move "
            f"{events(axes[: k + 1])}× (put slower axes outermost)"
            for i, outer in enumerate(axes) for k, inner in enumerate(axes) if k > i and inner.speed > outer.speed]


def scan_name(geometry, axes):
    present = {axis.type for axis in axes}
    return "_".join(["giwaxs" if geometry == "reflection" else "saxs", *(tag for kind, tag in NAME_TAGS if kind in present)])


def queue_item(*, name, geometry, q, exposure, axes, project="", title="", md=None, align="", align_angle=0.1, context=None):
    spec = dict(name=name, geometry=geometry, detectors=list(DETECTORS[q]), reads=list(READS[q]),
                exposure_s=float(exposure), scan_name=title or scan_name(geometry, axes), axes=[a.wire() for a in axes])
    if project:
        spec["project_name"] = project
    if md:
        spec["md"] = dict(md)
    if align and geometry == "reflection":
        spec.update(align=align, align_angle=float(align_angle))
    if context:
        spec["context"] = context
    return dict(name="acquire_from_spec", args=[spec], kwargs={}, item_type="plan")
