"""Approximate q coverage for planning; it does not replace a detector calibration.

SAXS is centred on the direct beam. WAXS has three panels on a horizontal arc. A 2 mm beamstop sets
the lowest angle. Adapted from smi-acquire (BSD-3-Clause).
"""

from functools import cache
from math import atan, degrees, hypot, pi, radians, sin, tan

import numpy as np

HC_EV_A = 12398.419843320026
SAXS_SIZE_MM = dict(qx=253.7, qy=288.8)
BEAMSTOP_RADIUS_MM = 1.0
PIXEL_MM, WAXS_DISTANCE_MM, WAXS_ROWS = 0.172, 273.0, 1475
BEAM_ROW, BEAM_COLUMN = 217.0, 319.0
PANELS = ((0, 206, -7.0), (206, 413, 0.0), (413, 619, 7.0))  # columns and tilt in degrees
WAXS_BLOCKED = (10.0, 14.0)
LABELS = dict(pil2M="SAXS Pilatus 2M", pil900KW="WAXS Pilatus 900kW")


def waxs_center_allowed(angle):
    return not WAXS_BLOCKED[0] <= angle <= WAXS_BLOCKED[1]


def q_from_angle(angle, energy):
    return 4 * pi * energy / HC_EV_A * sin(radians(max(angle, 0)) / 2)


def d_spacing_nm(low, high):
    return (2 * pi / high / 10 if high > 0 else None, 2 * pi / low / 10 if low > 0 else None)


@cache
def waxs_panel_angles():
    """Lowest and highest horizontal and vertical angles seen with the arc at zero."""
    middle = [(first + last - 1) / 2 for first, last, _ in PANELS]
    tilt = [radians(t) for *_, t in PANELS]
    offset = (BEAM_COLUMN - middle[1]) * PIXEL_MM
    centres = {1: np.array([offset, WAXS_DISTANCE_MM])}
    for side, fold in ((0, PANELS[0][1] - 0.5), (2, PANELS[2][0] - 0.5)):
        # Neighbouring panels meet at the fold between their columns.
        centres[side] = centres[1] + sum(
            sign * (middle[i] - fold) * PIXEL_MM * np.array([np.cos(tilt[i]), np.sin(tilt[i])]) for i, sign in ((1, 1), (side, -1)))
    points = [centres[i][:, None] + (middle[i] - np.arange(first, last)) * PIXEL_MM * np.array([[np.cos(tilt[i])], [np.sin(tilt[i])]])
              for i, (first, last, _) in enumerate(PANELS)]
    x, z = np.concatenate(points, axis=1)
    rows = (BEAM_ROW - np.array([[0], [WAXS_ROWS - 1]])) * PIXEL_MM
    vertical = -np.degrees(np.arctan2(rows, z))  # drawn with most of the detector above the beam
    horizontal = np.degrees(np.arctan2(x, z))
    return tuple((float(a.min()), float(a.max())) for a in (horizontal, vertical))


def waxs_half_width():
    return max(map(abs, waxs_panel_angles()[0]))


def nearest_zero(low, high):
    return 0.0 if low <= 0 <= high else min(low, high, key=abs)


def radial(x, y):
    return degrees(atan(hypot(tan(radians(x)), tan(radians(y)))))


def coverage(q, energy, saxs_distance_m, waxs_start, waxs_end, tiled):
    def row(detector, axis, shown, low, high):
        low, high = q_from_angle(low, energy), q_from_angle(high, energy)
        return dict(detector=detector, label=LABELS[detector], axis=axis, angular=dict(low_deg=shown[0], high_deg=shown[1]),
                    q_low=low, q_high=high, d_nm=d_spacing_nm(low, high))

    overall, directional = [], []
    if q != "waxs":
        distance = saxs_distance_m * 1000
        low = degrees(atan(BEAMSTOP_RADIUS_MM / distance))
        corner = degrees(atan(hypot(*SAXS_SIZE_MM.values()) / 2 / distance))
        overall.append(row("pil2M", "radial", (low, corner), low, corner))
        for axis, size in SAXS_SIZE_MM.items():
            high = degrees(atan(size / 2 / distance))
            directional.append(row("pil2M", axis, (-high, high), low, high))
    if q != "saxs":
        first, last = sorted((waxs_start, waxs_end)) if tiled else (waxs_start, waxs_start)
        x, y = (first - waxs_half_width(), last + waxs_half_width()), waxs_panel_angles()[1]
        low = max(radial(nearest_zero(*x), nearest_zero(*y)), degrees(atan(BEAMSTOP_RADIUS_MM / WAXS_DISTANCE_MM)))
        overall.append(row("pil900KW", "radial", x, low, max(radial(a, b) for a in x for b in y)))
        for axis, span in (("qx", x), ("qy", y)):
            directional.append(row("pil900KW", axis, span, abs(nearest_zero(*span)), max(map(abs, span))))
    return overall + directional
