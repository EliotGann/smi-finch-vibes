"""The curves of the single images, not spliced, and the export of them."""

import numpy as np
import pandas as pd
import pytest

import science as sci
from combined_runs import CombinedRun
from reduction_backend import SmiTiledBackend
from test_workflows import finish, workstation  # noqa: F401  (the fixture)

pytestmark = pytest.mark.skipif(sci.SCAN_AXES is None, reason="needs a newer smi-tiled")
MASK = {"static_regions": {}, "beamstops": {}}
SETTINGS = dict(n_q=60, n_chi=12, waxs_mask=MASK, saxs_mask=MASK, dezinger_threshold=None, solid_angle_correction=False)
SERIES = dict(seq_num=range(1, 7), frame=range(6), elapsed=[0, 30, 60, 90, 120, 150], waxs_arc=[20.0] * 6)


def reduced(columns, level, **select):
    run = CombinedRun("syn", columns, level)
    return sci.reduction("syn", "transmission", {**SETTINGS, **({"select": select} if select else {})}, lambda *a: None,
                         client={f"{sci.tb.CATALOG}/syn": run})


def table(columns, index=True):
    found = pd.DataFrame(columns)
    found.attrs["frame_is_index"] = index
    return found


def test_the_single_images_are_not_spliced_and_are_named():
    columns = dict(seq_num=range(1, 5), waxs_arc=[20.0, 40.0, 20.0, 40.0], incident_angle=[0.1, 0.1, 0.2, 0.2])
    result = reduced(columns, [10, 20, 30, 40], incident_angle=0.2)
    backend, axes = SmiTiledBackend(), table(columns)
    curves = backend.raw_curves(result, axes)
    assert list(curves) == ["image 3: WAXS arc 20°, Incidence angle 0.2°", "image 4: WAXS arc 40°, Incidence angle 0.2°"]
    assert [np.nanmax(c["y"]) for c in curves.values()] == [30.0, 40.0]  # each image is its own, nothing joined
    assert len(backend.raw_curves(reduced(SERIES, [1] * 6, frame="all"), table(SERIES, index=False), limit=3)) == 3


def test_the_export_has_the_single_images_not_spliced_in_one_table(workstation):
    import csv
    import io
    from zipfile import ZipFile

    from test_combined_analysis import combined_run

    _, call, ws = workstation
    ws.catalog["fixture-a"] = combined_run("fixture-a", {"seq_num": [1, 2, 3], "waxs_arc": [20.0, 40.0, 20.0], "incident_angle": [0.1, 0.1, 0.2]})
    call("reduce", uids=["fixture-a"], geometry="transmission", settings={})
    finish(call)
    zipped = call("export", uids=["fixture-a"], stream="primary", formats=["csv_iq_images"])
    with ZipFile(io.BytesIO(zipped)) as archive:
        name = next(n for n in archive.namelist() if n.endswith("iq_single_images_not_spliced.csv"))
        header = next(csv.reader(io.StringIO(archive.read(name).decode())))
    assert header[:3] == ["q (1/nm)", "I image 1: WAXS arc 20°, Incidence angle 0.1°", "I image 2: WAXS arc 40°, Incidence angle 0.1°"]
