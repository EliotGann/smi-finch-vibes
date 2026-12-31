"""Images taken for different times: the unit of I(q) says per second."""

import pytest

import science as sci
from combined_runs import CombinedRun

pytestmark = pytest.mark.skipif(sci.SCAN_AXES is None, reason="needs a newer smi-tiled")
MASK = {"static_regions": {}, "beamstops": {}}
SETTINGS = dict(n_q=60, n_chi=12, waxs_mask=MASK, saxs_mask=MASK, dezinger_threshold=None, solid_angle_correction=False)


def reduced(columns, level):
    run = CombinedRun("syn", columns, level)
    return sci.reduction("syn", "transmission", SETTINGS, lambda *a: None, client={f"{sci.tb.CATALOG}/syn": run})


def test_the_unit_says_per_second_when_images_were_taken_for_different_times():
    columns = dict(seq_num=range(1, 3), waxs_arc=[20.0, 40.0], exposure_set=[0.5, 5.0])
    result = reduced(columns, [5, 50])
    assert sci.intensity_unit({}, result) == "counts per steradian, per second"
    assert sci.intensity_unit({}, reduced(dict(seq_num=range(1, 3), waxs_arc=[20.0, 40.0]), [5, 50])) == "counts per steradian, per image"
