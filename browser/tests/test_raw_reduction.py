"""Compare native API output to direct smi-tiled integration of identical raw pixels."""

import numpy as np
import pytest
import xarray as xr
from fastapi.testclient import TestClient

from examples import Run
from server import Workstation, application
from science import ScanCache
from test_workflows import finish


@pytest.mark.parametrize("geometry", ["transmission", "grazing"])
def test_raw_detector_to_result(monkeypatch, tmp_path, geometry):
    from smi_tiled import loader, reduce_smi_combined, reduce_smi_gi
    import tiled.client

    monkeypatch.setenv("SMI_BROWSER_CACHE_DIR", str(tmp_path))
    uid = "raw-fixture"
    run = Run(uid, 1)
    run.metadata["start"]["num_points"] = 2
    raw = np.arange(2 * 32 * 36, dtype=float).reshape(2, 32, 36) % 41 + 2
    saxs = loader.SAXSGeometry(
        dist_m=1.0,
        poni1_m=0.002,
        poni2_m=0.003,
        beam_center_row_px=16,
        beam_center_col_px=18,
    )
    array = xr.DataArray(
        raw,
        dims=("waxs_arc", "row", "col"),
        coords={"waxs_arc": [0.0, 1.0]},
        attrs={
            "pixel1": saxs.pixel1_m,
            "pixel2": saxs.pixel2_m,
            "wavelength": saxs.wavelength_m,
            "dist": 1.0,
            "poni1": 0.002,
            "poni2": 0.003,
        },
    )
    detector = "saxs" if geometry == "transmission" else "waxs"

    class Loader:
        def __init__(self, **kw):
            self._loaded_geometry = {(uid, "saxs"): saxs}

        def _get_run(self, key):
            return run

        def loadSingleImage(self, key, **kw):
            return array.copy() if kw["detector"] == detector else None

    monkeypatch.setattr(loader, "TiledSMISWAXSLoader", Loader)
    monkeypatch.setattr(
        loader,
        "infer_detectors_and_steps",
        lambda *a, **kw: {"n_frames": 2, "sample_name": "fixture"},
    )
    monkeypatch.setattr(
        tiled.client, "from_uri", lambda _: {"smi/migration/" + uid: run}
    )
    ScanCache(uid).write_scalars("primary", {"seq_num": np.arange(2)})
    mask = {"static_regions": {}, "beamstops": {}}
    if geometry == "transmission":
        settings = dict(n_q=42, n_chi=18, saxs_mask=mask, dezinger_threshold=None)
        reference = reduce_smi_combined(uid, **settings)
    else:
        settings = dict(
            n_qxy=24,
            n_qz=20,
            incident_angle_deg=0.12,
            waxs_mask=mask,
            dezinger_threshold=None,
            waxs_cal_overrides={
                "panel_col_ranges": [[0, 32]],
                "panel_offsets_deg": [0],
                "beam_center_row": 18,
                "beam_center_col": 16,
            },
        )
        reference = reduce_smi_gi(uid, **settings)
    ws = Workstation()
    ws.user = lambda: "offline-operator"
    ws.catalog = {uid: run}
    with TestClient(application("fixture", ws)) as client:

        def call(action, **data):
            r = client.post(
                "/api/" + action, json=data, headers={"Authorization": "Bearer fixture"}
            )
            assert r.is_success, r.text
            return r.json()

        call("reduce", uids=[uid], geometry=geometry, settings=settings)
        finish(call)
        product = call("products", uid=uid)
        if geometry == "transmission":
            actual = product["curves"]["I"]
            np.testing.assert_allclose(actual["x"], reference.merged_iq.q.values)
            np.testing.assert_allclose(
                np.array(actual["y"], dtype=float),
                reference.merged_iq.I.values,
                equal_nan=True,
                rtol=1e-10,
            )
        else:
            actual = product["maps"]["qxy / qz"]
            np.testing.assert_allclose(actual["x"], reference.qxy_grid)
            np.testing.assert_allclose(
                np.array(actual["z"], dtype=float),
                reference.summed.T,
                equal_nan=True,
                rtol=1e-10,
            )


def test_curves_for_comparison():
    """Each detector's curve where it exists, and the image nearest to each asked energy."""
    from types import SimpleNamespace
    import pandas as pd
    import xarray as xr
    from reduction_backend import SmiTiledBackend

    q = [1.0, 2.0]
    result = SimpleNamespace(
        merged_iq=xr.Dataset({"I": ("q", [1.0, 2.0]), "saxs_I": ("q", [1.0, np.nan]), "waxs_I": ("q", [np.nan, np.nan])}, coords={"q": q}),
        per_frame_iq=xr.Dataset({"I": (("frame", "q"), [[1.0, 1.0], [2.0, 2.0], [3.0, 3.0]])}, coords={"q": q}))
    backend = SmiTiledBackend()
    assert list(backend.parts(result)["parts"]) == ["I", "saxs_I"] and backend.parts(result)["images"] == 3
    assert backend.parts(SimpleNamespace()) == dict(parts={}, images=0)
    axes = pd.DataFrame(dict(energy_ev=[7100.0, 7112.2, 7130.0]))
    found = backend.at_energies(result, axes, [7112, 7113, 7200])
    assert [(c["energy"], c["y"][0]) for c in found] == [(7112.2, 2.0), (7130.0, 3.0)]
    assert backend.at_energies(result, pd.DataFrame(dict(x=[1, 2, 3])), [7112]) == []
