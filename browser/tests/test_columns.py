"""Signals in words, and what Primary plots first."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

import science


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_names_and_first_plot(tmp_path):
    (tmp_path / "columns.mjs").write_text(Path(science.__file__).with_name("columns.js").read_text())
    (tmp_path / "run.mjs").write_text("""
        import { columnName, defaultAxes } from './columns.mjs';
        const numbers = [1, 2, 3];
        const scan = { frame: numbers, seq_num: numbers, pil2M_stats1_total: numbers, pil900KW_stats1_total: numbers, piezo_y: numbers, waxs_arc: numbers };
        const grid = { ...scan, piezo_x: numbers };
        const dims = (...fields) => ({ hints: { dimensions: fields.map((f) => [[f], 'primary']) } });
        console.log(JSON.stringify({
          names: ['pil2M_stats1_total', 'pil900KW_stats3_total_corrected', 'pil2M_motor_z_user_setpoint', 'piezo_y', 'energy_energy', 'ts_x', 'odd_thing',
                  'incident_angle', 'stage_phi', 'elapsed', 'energy_set', 'x', 'linkam_temperature'].map(columnName),
          line: defaultAxes(scan, dims('piezo_y')), map: defaultAxes(grid, dims('piezo_x', 'piezo_y')),
          count: defaultAxes({ frame: numbers, time: numbers }, dims('time')), bare: defaultAxes({ frame: numbers, seq_num: numbers }, {}),
          missing: defaultAxes(scan, dims('gone')) }));""")
    out = json.loads(subprocess.run(["node", "run.mjs"], cwd=tmp_path, check=True, capture_output=True, text=True).stdout)
    assert out["names"] == ["SAXS total counts", "WAXS counts in region 3 (corrected)", "SAXS distance (Z), asked for", "Fine stage Y", "Energy (eV)", "ts_x", "odd_thing",
                           "Incidence angle (°)", "Sample rotation (Coarse stage φ)", "Elapsed time (s)", "Energy asked for (eV)",
                           "Position X, from the centre", "Temperature (Heating stage)"]
    assert out["line"] == {"x": "piezo_y", "y": "pil2M_stats1_total", "z": ""}
    assert out["map"] == {"x": "piezo_x", "y": "piezo_y", "z": "pil2M_stats1_total"}
    assert out["count"] == {"x": "time", "y": "", "z": ""} and out["bare"] == {"x": "frame", "y": "", "z": ""}
    assert out["missing"]["x"] == "frame"
