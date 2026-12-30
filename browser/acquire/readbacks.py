"""Read-only SMI microscope telemetry, independent of the worker's command history."""

import math
from time import time

from epics import ca, caget_many

from .addresses import BOOK


def number(raw):
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


FOILS = [f"{bank}_{foil}" for bank in (1, 2) for foil in range(1, 13)]


def foils():
    """Actual position enums, not command PVs. Foil 'Open' means inserted at SMI."""
    address = BOOK.get("foil")
    return {foil: address and address % foil.replace("_", "-") for foil in FOILS}


def read_many(pvs):
    # FastAPI dispatches this read through a thread pool. Use the same CA
    # context across polls so the threads reuse the established channels.
    ca.use_initial_context()
    known = {name: pv for name, pv in pvs.items() if pv}
    values = caget_many(
        list(known.values()), as_string=True, count=1, connection_timeout=0.7, timeout=0.15
    )
    return {**dict.fromkeys(pvs), **dict(zip(known, values, strict=True))}


def read_numbers(pvs):
    """Values without the rounding of a record's display precision."""
    ca.use_initial_context()
    known = {name: pv for name, pv in pvs.items() if pv}
    values = caget_many(list(known.values()), as_string=False, count=1, connection_timeout=0.7, timeout=0.15)
    return {**dict.fromkeys(pvs), **{name: number(value) for name, value in zip(known, values, strict=True)}}


def photon_energy(readings):
    bragg = number(readings["bragg"])
    if bragg is None or not 0 < bragg < 90:
        return None
    return 12398.42 / (2 * 3.1293 * math.sin(math.radians(bragg)))


def attenuation(readings, energy):
    """Same measured foil tables as the live SMI profile."""
    if energy is None or not all(readings[k] in ("Open", "Not Open") for k in FOILS):
        return None
    try:
        from smi_beamline.devices import attenuator_data as tables
    except ImportError:
        return None  # The worker profile's calibration is not installed on this workstation.
    if not tables.ENERGY_MIN_EV <= energy <= tables.ENERGY_MAX_EV:
        return None
    return number(tables.attenuation_factor([k for k in FOILS if readings[k] == "Open"], energy))


def pose_pvs(cfg):
    stacks = dict(piezo=cfg.epics.piezo_motors or cfg.epics.motors, stage=cfg.epics.stage_motors)
    return {f"{name}_{axis}": motors[axis] + ".RBV" for name, motors in stacks.items()
            for axis in ("x", "y", "z", "th", "theta", "chi", "phi") if axis in motors}


def read_pose(camera):
    """Where the sample stages are now, at full precision."""
    return read_numbers(pose_pvs(camera.config))


def read_limits(camera):
    """The motors' own travel, {axis: (low, high)}, for the axes where both limits can be read and differ."""
    pvs = {f"{name}.{end}": pv.removesuffix(".RBV") + f".{end}" for name, pv in pose_pvs(camera.config).items() for end in ("LLM", "HLM")}
    values = read_numbers(pvs)
    return {name: (values[f"{name}.LLM"], values[f"{name}.HLM"]) for name in pose_pvs(camera.config)
            if None not in (values[f"{name}.LLM"], values[f"{name}.HLM"]) and values[f"{name}.LLM"] < values[f"{name}.HLM"]}


def microscope_status(camera):
    from . import overlays

    cfg = camera.config
    pvs = {"shutter": BOOK.get("photon"), "bragg": BOOK.get("bragg"), **foils(), **pose_pvs(cfg)}
    marks = overlays.pvs(cfg.epics.camera_prefix, overlays.ON_AXIS)
    readings = read_many({**pvs, **{f"mark_{k}": pv for k, pv in marks.items()}})
    marks = overlays.parse({k: readings[f"mark_{k}"] for k in marks}, overlays.ON_AXIS, cfg.ui.display_max_dim)
    beam = overlays.active(marks)
    pose = {
        name: number(raw) for name, raw in readings.items() if name.startswith(("piezo_", "stage_"))
    }
    return dict(
        shutter=readings["shutter"] or "Unknown",
        attenuation=attenuation(readings, photon_energy(readings)),
        pose=pose,
        center=beam and beam["center"],
        beam_size=beam and beam["size"],
        overlays=marks,
        matrix=cfg.calibration.matrix,
        huber_matrix=cfg.calibration.huber_matrix,
        units=cfg.ui.motor_units,
        size=camera.display_size,
        max_points=cfg.ui.max_grid_points,
        timestamp=time(),
    )
