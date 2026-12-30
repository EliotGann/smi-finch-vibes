"""The sample table, the guess at which scans are measurements, and small pictures."""

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

import science


def run_node(tmp_path, script):
    here = Path(science.__file__).parent
    for name in ("scanKinds.js", "sampleTable.js"):
        (tmp_path / name.replace(".js", ".mjs")).write_text((here / name).read_text().replace("'./scanKinds'", "'./scanKinds.mjs'"))
    (tmp_path / "run.mjs").write_text(script)
    return json.loads(subprocess.run(["node", "run.mjs"], cwd=tmp_path, check=True, capture_output=True, text=True).stdout)


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_kinds_of_scans_from_real_start_documents(tmp_path):
    out = run_node(tmp_path, """
        import { kindOf, unnamed } from './scanKinds.mjs';
        const real = 'PW_S30__16.10keV_wa20.0_sdd5.0m_{energy_energy:.2f}eV_wa{waxs_arc:04.1f}_sdd{pil2M_motor_z:.1f}mm';
        const rows = [
          { plan_name: 'count', sample_name: 'test_test', detectors: 'pil2M', motors: [] },
          { plan_name: 'count', sample_name: 'snapshot{energy_energy:.2f}eV_wa{waxs_arc:04.1f}_sdd{pil2M_motor_z:.1f}mm', detectors: 'pil900KW' },
          { plan_name: 'count', sample_name: real, detectors: 'pil900KW, pil2M' },
          { plan_name: 'count', sample_name: real, detectors: 'OAV_writing' },
          { plan_name: 'rel_scan', sample_name: real, detectors: 'pil900KW', motors: ['piezo_y'], num_points: 5 },
          { plan_name: 'rel_scan', sample_name: real, detectors: 'pil2M', motors: ['piezo_y'], num_points: 41 },
          { plan_name: 'rel_scan', sample_name: real, detectors: 'pil2M', motors: ['bdm_th'], num_points: 5 },
          { plan_name: 'rel_scan', sample_name: 'test_test', detectors: 'pil2M', motors: ['piezo_th'], num_points: 21 },
          { plan_name: 'list_scan', sample_name: real, motors: ['energy'], num_points: 80 },
          { plan_name: 'grid_scan', sample_name: 'x', motors: ['piezo_x', 'piezo_y'], num_points: 836 },
          { plan_name: 'calibrate_epu_lookup', sample_name: 'test_test' },
          { plan_name: 'run_xrr_bdm_saxs', sample_name: 'test_test' },
        ];
        console.log(JSON.stringify({ kinds: rows.map(kindOf), unnamed: ['', 'Test', 'test_testeV_wa_sddmm', 'AGB'].map(unnamed) }));""")
    assert out["kinds"] == ["test", "test", "measurement", "test", "measurement", "alignment", "alignment", "alignment",
                            "measurement", "measurement", "alignment", "measurement"]
    assert out["unnamed"] == [True, True, True, False]


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_one_row_for_each_sample(tmp_path):
    out = run_node(tmp_path, """
        import { sampleOf, summarize, sortRows } from './sampleTable.mjs';
        const name = (s, kev) => `${s}__${kev}keV_wa20.0_sdd5.0m_{energy_energy:.2f}eV_wa{waxs_arc:04.1f}_sdd{pil2M_motor_z:.1f}mm`;
        const row = (uid, s, o) => ({ uid, plan_name: 'count', sample_name: name(s, '16.10'), detectors: 'pil2M', exit_status: 'success', time: '2026-07-24 11:00', motors: [], ...o });
        const rows = [row('a', 'S1', { time: '2026-07-25 08:00', detectors: 'pil900KW, pil2M', energy_ev: 16100 }), row('b', 'S1', { exit_status: 'abort', energy_ev: 2450 }),
          row('c', 'S2', { motors: ['energy'], plan_name: 'list_scan', exit_status: 'fail' }), row('d', 'test_test', { sample_name: 'test_test' })];
        const all = summarize(rows), only = summarize(rows, true), s1 = all.find((s) => s.name === 'S1');
        console.log(JSON.stringify({ name: sampleOf(rows[0].sample_name), s1, names: all.map((s) => s.name), only: only.map((s) => s.name),
          byLast: sortRows(all, 'last', true).map((s) => s.name), byName: sortRows(all, 'name', false).map((s) => s.name), byScans: sortRows(all, 'scans', true)[0].name }));""")
    assert out["name"] == "PW_S1".replace("PW_S1", "S1")
    s1 = out["s1"]
    assert (s1["scans"], s1["saxs"], s1["waxs"], s1["ok"], s1["stopped"], s1["last"], s1["uids"]) == (2, 2, 1, 1, 1, "2026-07-25 08:00", ["a", "b"])
    assert s1["energy"] == "2 energies, 2.45 to 16.1 keV"
    assert out["names"] == ["S1", "S2", "test_test"] and out["only"] == ["S1", "S2"]
    assert out["byName"] == ["S1", "S2", "test_test"] and out["byScans"] == "S1" and out["byLast"][0] == "S1"


def test_a_thumbnail_is_small_and_leaves_masked_pixels_out():
    frame = np.full((1000, 800), 10.0)
    frame[:, 300:500] = -1
    frame[500, 100] = 1e6
    shown = science.thumbnail(frame, 96)
    z = np.array(shown["z"], dtype=float)
    assert max(z.shape) <= 96 and shown["shape"] == (1000, 800)
    assert np.isnan(z[:, 36]).all() and not np.isnan(z[:, 5]).any() and np.nanmax(z) == 255  # a masked region stays empty
    assert science.thumbnail(np.zeros((40, 30)))["z"].shape == (40, 30)  # nothing but zeros is data, not masked
