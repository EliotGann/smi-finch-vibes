"""A series drawn against time, the curves of the single images, and what an image was taken for."""

import numpy as np
import pandas as pd
import pytest

import science as sci
from combined_runs import CombinedRun
from reduction_backend import SmiTiledBackend

pytestmark = pytest.mark.skipif(sci.SCAN_AXES is None, reason="needs a newer smi-tiled")
MASK = {"static_regions": {}, "beamstops": {}}
SETTINGS = dict(n_q=60, n_chi=12, waxs_mask=MASK, saxs_mask=MASK, dezinger_threshold=None, solid_angle_correction=False)


def reduced(columns, level, **select):
    run = CombinedRun("syn", columns, level)
    return sci.reduction("syn", "transmission", {**SETTINGS, **({"select": select} if select else {})}, lambda *a: None,
                         client={f"{sci.tb.CATALOG}/syn": run})


def table(columns, index=True):
    found = pd.DataFrame(columns)
    found.attrs["frame_is_index"] = index
    return found


SERIES = dict(seq_num=range(1, 7), frame=range(6), elapsed=[0, 30, 60, 90, 120, 150], waxs_arc=[20.0] * 6)


def test_a_time_series_is_drawn_against_its_time_and_not_merged():
    result = reduced(SERIES, [10, 20, 30, 40, 50, 60])
    assert sci.merged_text(sci.merged_frames(result)) == "1 of 6 images: Image in series 0"
    shown = SmiTiledBackend().waterfall(result, table(SERIES, index=False))
    assert shown["axis"] == "elapsed" and shown["unit"] == "s" and shown["series"] == "elapsed"
    assert list(shown["x"]) == [0, 30, 60, 90, 120, 150] and shown["z"].shape[0] == 6
    assert [row[np.isfinite(row)][0] for row in shown["z"]] == [10, 20, 30, 40, 50, 60]


def test_a_long_series_is_in_minutes():
    columns = dict(SERIES, elapsed=[0, 300, 600, 900, 1200, 1500])
    shown = SmiTiledBackend().waterfall(reduced(columns, [1] * 6), table(columns, index=False))
    assert shown["unit"] == "min" and list(shown["x"]) == [0, 5, 10, 15, 20, 25]


def test_energy_is_offered_not_default_and_other_choices_stay_as_they_are():
    columns = dict(seq_num=range(1, 13), waxs_arc=[20.0] * 12, energy_set=np.arange(12) + 2450.0, incident_angle=[0.1] * 6 + [0.2] * 6)
    result = reduced(columns, np.arange(1, 13) * 10, incident_angle=0.2)
    backend = SmiTiledBackend()
    nothing = backend.waterfall(result, table(columns))
    assert "axis" not in nothing and [a["name"] for a in nothing["offered"]] == ["energy"] and nothing["series"] is None
    shown = backend.waterfall(result, table(columns), "energy")
    assert shown["images"] == [6, 7, 8, 9, 10, 11] and list(shown["x"]) == list(range(2456, 2462))  # the incidence angle that was chosen


def test_one_arm_angle_in_a_waterfall_and_a_note_says_so():
    columns = dict(seq_num=range(1, 7), frame=[0, 0, 1, 1, 2, 2], waxs_arc=[20.0, 40.0] * 3, elapsed=[0, 5, 10, 15, 20, 25])
    shown = SmiTiledBackend().waterfall(reduced(columns, [1, 2, 3, 4, 5, 6], frame="all"), table(columns, index=False), "frame")
    assert shown["images"] == [0, 2, 4] and shown["note"] == "WAXS arc 20° only"




def test_a_long_series_offers_its_first_image_and_averaging_and_is_drawn_against_time():
    n = 300
    long = table(dict(seq_num=range(n), frame=range(n), elapsed=np.arange(n) * 2.0), index=False)
    found = sci.scan_axes(long)
    assert found["series"] == "elapsed" and [(a["name"], a["count"], a["values"]) for a in found["axes"]] == [("frame", n, [0.0])]
    assert sci.scan_axes(table(dict(seq_num=[1, 2, 3], energy_set=[1, 2, 3]), index=True))["series"] is None
