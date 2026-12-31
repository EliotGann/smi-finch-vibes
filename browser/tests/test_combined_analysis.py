"""Scans that vary several things in one run: what the Analysis window offers, calls and calls it."""

import io
from dataclasses import replace
from zipfile import ZipFile

import pandas as pd
import pytest

import science as sci
from examples import DataFrameClient, Run, synthetic_result
from test_workflows import finish, workstation  # noqa: F401  (the fixture)

pytestmark = pytest.mark.skipif(sci.SCAN_AXES is None, reason="needs a newer smi-tiled")

TABLE = dict(
    seq_num=[1, 2, 3, 4, 5, 6],
    waxs_arc=[20.0, 40.0, 20.0, 40.0, 20.0, 40.0],
    incident_angle=[0.1, 0.1, 0.2, 0.2, 0.3, 0.3],
)


def combined_run(uid, table=TABLE):
    run = Run(uid, 1)
    run["primary"]["internal"] = DataFrameClient(pd.DataFrame(table))
    return run


def test_what_a_scan_varies_in_words():
    table = pd.DataFrame(TABLE)
    table.attrs["frame_is_index"] = True
    found = sci.scan_axes(table)
    assert [a["name"] for a in found["axes"]] == ["incident_angle"]  # the arm angle is joined, not offered
    assert found["axes"][0] == dict(name="incident_angle", label="Incidence angle", unit="°", values=[0.1, 0.2, 0.3], first=0.1, count=3)
    assert found["labels"][3] == "WAXS arc 40°, Incidence angle 0.2°"  # the image number is on screen already
    plain = pd.DataFrame(dict(seq_num=[1, 2], frame=[0, 1]))
    plain.attrs["frame_is_index"] = True
    assert sci.scan_axes(plain)["labels"] == ["", ""]


def test_the_window_offers_the_choices_of_a_scan(workstation):
    _, call, ws = workstation
    ws.catalog["fixture-a"] = combined_run("fixture-a")
    found = call("scan-axes", uid="fixture-a")
    assert [a["name"] for a in found["axes"]] == ["incident_angle"] and len(found["labels"]) == 6
    assert call("scan-axes", uid="fixture-b")["axes"] == []


def test_the_choice_reaches_the_reduction_and_the_result_says_what_it_holds(workstation, monkeypatch):
    _, call, ws = workstation
    ws.catalog["fixture-a"] = combined_run("fixture-a", {**TABLE, **{k: v[:3] for k, v in TABLE.items()}})
    asked = []

    def reduced(**params):
        asked.append(params["select"])
        merged = dict(images=2, of=3, chosen={"incident_angle": 0.2})
        return replace(synthetic_result(**params), reduction_parameters=dict(merged_frames=merged))

    monkeypatch.setattr(sci, "reduce_smi_combined", reduced)
    call("reduce", uids=["fixture-a"], geometry="transmission", settings={"select": {"incident_angle": 0.2}})
    finish(call)
    assert asked == [{"incident_angle": 0.2}]
    assert call("products", uid="fixture-a")["merged"] == "2 of 3 images: Incidence angle 0.2°"
    ws.results.clear()  # and after a restart
    assert call("products", uid="fixture-a")["merged"] == "2 of 3 images: Incidence angle 0.2°"
    assert call("overlay", uids=["fixture-a"])["fixture-a"]["merged"] == "2 of 3 images: Incidence angle 0.2°"
    curves = call("frame-curves", uid="fixture-a")
    assert curves["labels"] == ["WAXS arc 20°, Incidence angle 0.1°", "WAXS arc 40°, Incidence angle 0.1°",
                                "WAXS arc 20°, Incidence angle 0.2°"]


def test_a_choice_must_be_an_object():
    with pytest.raises(ValueError, match="select must be a JSON object"):
        sci.reduction("x", "transmission", dict(select="all"), lambda *a: None)


def test_every_per_image_file_says_which_image_it_is(workstation, monkeypatch):
    _, call, ws = workstation
    ws.catalog["fixture-a"] = combined_run("fixture-a", {k: v[:3] for k, v in TABLE.items()})
    call("reduce", uids=["fixture-a"], geometry="transmission", settings={})
    finish(call)
    ws.results.clear()  # a result read back from the cache has no scan values of its own
    zipped = call("export", uids=["fixture-a"], stream="primary", formats=["csv_iq", "csv_scalars"])
    with ZipFile(io.BytesIO(zipped)) as archive:
        names = [n.rsplit("/", 1)[-1] for n in archive.namelist() if "per_frame_iq" in n]
    print(sorted(names))
    assert sorted(names) == ["iq_frame_0000_waxs_arc=20.0_incident_angle=0.1.csv", "iq_frame_0001_waxs_arc=40.0_incident_angle=0.1.csv",
                             "iq_frame_0002_waxs_arc=20.0_incident_angle=0.2.csv"]


def test_one_value_of_each_axis_through_the_real_reduction(monkeypatch):
    import numpy as np
    from combined_runs import CombinedRun

    monkeypatch.setattr(sci.tb, "TILED_URI", "unused")
    columns = dict(seq_num=range(1, 7), waxs_arc=[20.0, 40.0] * 3, incident_angle=[0.1, 0.1, 0.2, 0.2, 0.3, 0.3])
    run = CombinedRun("syn", columns, [10, 20, 30, 40, 50, 60])
    mask = {"static_regions": {}, "beamstops": {}}
    settings = dict(n_q=60, n_chi=12, waxs_mask=mask, saxs_mask=mask, dezinger_threshold=None, solid_angle_correction=False)

    def reduce(**select):
        return sci.reduction("syn", "transmission", {**settings, **({"select": select} if select else {})}, lambda *a: None,
                             client=run.catalog())

    first, third = reduce(), reduce(incident_angle=0.3)
    low, high = (np.nanmin(r.merged_iq.I.values) for r in (first, third)), (np.nanmax(r.merged_iq.I.values) for r in (first, third))
    assert list(low) == [10.0, 50.0] and list(high) == [20.0, 60.0]
    assert sci.merged_text(sci.merged_frames(third)) == "2 of 6 images: Incidence angle 0.3°"
    assert sci.merged_text(sci.merged_frames(reduce(incident_angle="all"))) == "6 of 6 images: Incidence angle averaged"
    with pytest.raises(ValueError, match="No image has incidence angle 0.25"):
        reduce(incident_angle=0.25)


def test_a_grazing_result_read_back_from_the_cache_says_what_it_holds(tmp_path, monkeypatch):
    from reduction_backend import SmiTiledBackend

    monkeypatch.setenv("SMI_BROWSER_CACHE_DIR", str(tmp_path))
    merged = dict(images=2, of=6, chosen={"incident_angle": 0.2})
    result = replace(synthetic_result("film", geometry="grazing", progress=lambda *a: None), merged_frames=merged)
    sci.cache_result("film", result, dict(geometry="grazing"))
    restored, params = SmiTiledBackend().restore("film")
    assert sci.merged_text(sci.merged_frames(restored, params)) == "2 of 6 images: Incidence angle 0.2°"
    assert SmiTiledBackend().products(restored, None, params)["merged"] == "2 of 6 images: Incidence angle 0.2°"
