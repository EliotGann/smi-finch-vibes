"""Backgrounds connected to scans afterwards."""

import io
import json
from zipfile import ZipFile

import numpy as np
import pandas as pd
import pytest

import references
import science as sci
from examples import DataFrameClient, Run
from test_workflows import finish, workstation  # noqa: F401  (the fixture)

pytestmark = pytest.mark.skipif(sci.SCAN_AXES is None, reason="needs a newer smi-tiled")


def table(columns, index=True):
    found = pd.DataFrame(columns)
    found.attrs["frame_is_index"] = index
    return found


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SMI_BROWSER_CACHE_DIR", str(tmp_path))
    return tmp_path


def test_a_connection_survives_a_restart_and_is_undone(home):
    references.connect(["a", "b"], "bkg", 1, dict(a="#1 film", b="#2 film", bkg="#3 empty"))
    assert references.read()["a"] == dict(references.read()["a"], reference="bkg", factor=1.0, scan="#1 film", reference_name="#3 empty")
    assert references.backgrounds(references.read()) == {"bkg": ["a", "b"]}
    assert json.loads((home / "references.json").read_text())["version"] == 1
    references.refactor("a", 0.8)
    assert references.read()["a"]["factor"] == 0.8 and references.read()["b"]["factor"] == 1.0
    references.disconnect(["a"])
    assert list(references.read()) == ["b"]
    with pytest.raises(ValueError, match="own background"):
        references.connect(["x"], "x", 1, {})
    with pytest.raises(ValueError, match="background of its own"):
        references.connect(["c"], "b", 1, {})
    with pytest.raises(ValueError, match="background of others"):
        references.connect(["bkg"], "z", 1, {})
    for bad in (0, -1, float("nan"), "x"):
        with pytest.raises(ValueError):
            references.refactor("b", bad)


def test_candidates_by_the_run_the_sample_and_the_name():
    start = dict(uid="u", scan_id=50, sample_id="S1", project_name="film")
    rows = [dict(uid="u", scan_id=50, sample_name="film"),
            dict(uid="a", scan_id=48, sample_name="film_bkg_{energy_energy}", project="film"),
            dict(uid="b", scan_id=10, sample_name="other", background=True, sample_id="S1", project="film"),
            dict(uid="c", scan_id=49, sample_name="Empty capillary"),
            dict(uid="d", scan_id=47, sample_name="film2"), dict(uid="e", scan_id=46, sample_name="bgsample")]
    found = references.candidates(rows, start)
    assert [c["uid"] for c in found] == ["b", "a", "c"]
    assert found[0]["reasons"] == ["marked as a background", "same sample", "same project"] and found[1]["reasons"] == ["named like a background", "same project"]


def test_a_background_must_agree_in_energy_angle_and_incidence():
    scan = references.setup(table(dict(energy_energy=[13500.0] * 4, waxs_arc=[20.0, 20.0, 40.0, 40.0], incident_angle=[.1, .1, .2, .2])), {})
    same = references.setup(table(dict(energy_energy_setpoint=[13500.0] * 3, waxs_arc=[20.0, 40.0, 60.0], incident_angle=[.1, .2, .3])), {})
    assert references.problems(scan, same) == []
    other = references.setup(table(dict(energy_energy=[12000.0] * 2, waxs_arc=[20.0, 30.0])), {})
    assert references.problems(scan, other) == ["Energy: the scan has 13500 eV, the background 12000 eV",
                                                "WAXS arc: the scan has 40°, the background 20°, 30°",
                                                "Incidence angle is known for the scan but not for the background"]
    held = references.setup(table(dict(seq_num=[1])), {"energy_energy": 13500.0, "waxs_arc": 20.00011})
    assert references.problems(references.setup(table(dict(waxs_arc=[20.0, 20.0001])), {}), held) == []  # flicker is not a difference


def test_a_factor_is_suggested_from_the_monitors():
    a = dict(monitor=(500.0, "ring_current"), time=2.0)
    b = dict(monitor=(400.0, "ring_current"), time=1.0)
    assert references.suggest_factor(a, b) == dict(factor=2.5, basis="ring current 500 / 400, exposure 2 s / 1 s")
    assert references.suggest_factor(dict(a, per_second=True), b)["factor"] == 1.25
    assert references.suggest_factor(a, dict(b, monitor=(400.0, "xbpm3_sumX"))) is None and references.suggest_factor(a, {}) is None
    assert references.monitor(table(dict(pin_diode_current2_mean_value=[2.0, 4.0])), {"ring_current": 1}) == (3.0, "pin_diode_current2_mean_value")


def scan(uid, i, name, **more):
    run = Run(uid, i)
    run["primary"]["internal"] = DataFrameClient(pd.DataFrame(dict(seq_num=[1, 2, 3], energy_energy=[13500.0] * 3, waxs_arc=[20.0] * 3, **more)))
    run.metadata["start"]["sample_name"] = name
    return run


def test_connecting_in_the_window_and_in_the_export(workstation):
    _, call, ws = workstation
    ws.catalog["fixture-a"], ws.catalog["fixture-b"] = scan("fixture-a", 1, "film"), scan("fixture-b", 2, "film_bkg")
    ws.catalog["fixture-c"] = scan("fixture-c", 3, "other")
    ws.catalog["fixture-c"]["primary"]["internal"] = DataFrameClient(pd.DataFrame(dict(seq_num=[1, 2, 3], energy_energy=[9000.0] * 3, waxs_arc=[20.0] * 3)))
    names = {"fixture-a": "#1 film", "fixture-b": "#2 film_bkg", "fixture-c": "#3 other"}
    checked = call("reference-check", uids=["fixture-a", "fixture-c"], reference="fixture-b")["verdicts"]
    assert checked["fixture-a"]["problems"] == [] and "Energy" in checked["fixture-c"]["problems"][0]
    refused = pytest.raises(AssertionError, call, "reference-set", uids=["fixture-a", "fixture-c"], reference="fixture-b", names=names)
    assert "#3 other: Energy: the scan has 9000 eV, the background 13500 eV" in refused.value.args[0]
    assert call("references")["links"] == {}  # nothing was half done
    done = call("reference-set", uids=["fixture-a"], reference="fixture-b", names=names, factor=1.5)
    assert done["backgrounds"] == {"fixture-b": ["fixture-a"]} and done["links"]["fixture-a"]["factor"] == 1.5
    assert call("references")["links"]["fixture-a"]["reference_name"] == "#2 film_bkg"
    call("reduce", uids=["fixture-a", "fixture-b"], geometry="transmission", settings={})
    finish(call)
    zipped = call("export", uids=["fixture-a"], stream="primary", formats=["csv_iq", "csv_iq_images"])
    with ZipFile(io.BytesIO(zipped)) as archive:
        files = {n.rsplit("/", 1)[-1]: archive.read(n) for n in archive.namelist()}
    note = json.loads(files["background.json"])
    assert note["factor"] == 1.5 and note["background_uid"] == "fixture-b" and "raw data are not changed" in note["subtracted"]
    lines = files["iq_background_subtracted.csv"].decode().splitlines()
    first = [float(v) for v in lines[1].split(",")]
    assert lines[0].endswith("I - 1.5 x I_background") and first[3] == pytest.approx(first[1] - 1.5 * first[2])
    assert files["iq_single_images_not_spliced.csv"].decode().splitlines()[0].startswith("q (1/nm),I image 1")
    assert call("reference-factor", uid="fixture-a", factor=2)["links"]["fixture-a"]["factor"] == 2
    assert call("reference-remove", uids=["fixture-a"])["links"] == {}
