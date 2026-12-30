"""What of a detector frame is sent to be shown, and how it is colored."""

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

import science


def frame():
    counts = np.arange(1000 * 1200, dtype=np.int32).reshape(1000, 1200) % 97
    counts[:, 500:520] = -1
    counts[700, 900] = 5000
    return counts


def test_the_whole_frame_counts_for_the_range_even_where_pixels_are_left_out():
    shown = science.visible_frame(frame(), None)
    assert shown["shape"] == (1000, 1200) and shown["z"].shape[1] <= 512
    assert shown["visible"] == [0, 5000]


def test_a_zoomed_part_has_every_pixel_and_its_own_range():
    shown = science.visible_frame(frame(), [490, 530, 10, 40], cursor=[495.7, 20.2])
    assert shown["z"].shape == (30, 40) and shown["x"][0] == 490.5 and shown["y"][-1] == 39.5
    assert shown["visible"][1] < 97 and shown["shape"] == (1000, 1200)
    cross = shown["cross"]
    assert cross["label"] == [495, 20] and cross["value"] == frame()[20, 495]
    assert len(cross["row"]) == 40 and cross["row"][10] is None and len(cross["column"]) == 30


def test_an_all_masked_part_has_no_range():
    assert science.visible_frame(frame(), [500, 520, 0, 9])["visible"] is None


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_colors_and_zoom(tmp_path):
    source = Path(science.__file__).with_name("imageView.js").read_text().replace("import { useEffect, useRef } from 'react';", "")
    (tmp_path / "view.mjs").write_text(source)
    (tmp_path / "run.mjs").write_text("""
        import { colorValues, zoomAt, boxView } from './view.mjs';
        const full = { x: [0, 100], y: [50, 0] };
        const near = zoomAt(full, full, { x: 25, y: 40 }, 0.5);
        console.log(JSON.stringify({
          log: colorValues([[-1, 0, 1, 100, null, 50]], true, 10, [[1, 1, 1, 1, 1, 0]]),
          linear: colorValues([[-1, 0, 7]], false, 0), signed: colorValues([[-1, 0]], false, 0, null, true),
          near, whole: zoomAt(near, full, { x: 25, y: 40 }, 2), box: boxView({ x: 90, y: 10 }, { x: 130, y: 30 }, full) }));""")
    out = json.loads(subprocess.run(["node", "run.mjs"], cwd=tmp_path, check=True, capture_output=True, text=True).stdout)
    assert out["log"] == [[None, 1, 1, 2, None, None]]  # 0 and all below the limit get its color; negative and masked none
    assert out["linear"] == [[None, 0, 7]] and out["signed"] == [[-1, 0]]
    assert out["near"] == {"x": [12.5, 62.5], "y": [45, 20]} and out["whole"] is None  # the point stays where it is
    assert out["box"] == {"x": [90, 100], "y": [30, 10]}


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_q_of_a_saxs_pixel(tmp_path):
    source = Path(science.__file__).with_name("imageView.js").read_text().replace("import { useEffect, useRef } from 'react';", "")
    (tmp_path / "view.mjs").write_text(source)
    (tmp_path / "run.mjs").write_text("""
        import { qAt } from './view.mjs';
        const saxs = { row: 1005, col: 752, sdd_mm: 5000, wavelength_angstrom: 0.77 };
        // the picture counts rows up from the bottom: picture row 673 of 1679 is row 1005 from the top
        console.log(JSON.stringify([qAt(saxs, 0.172, 1679, 752, 673), qAt(saxs, 0.172, 1679, 852, 673), qAt(saxs, 0.172, 1679, 752, 773), qAt(null, 0.172, 1679, 1, 1)]));""")
    centre, right, above, none = json.loads(subprocess.run(["node", "run.mjs"], cwd=tmp_path, check=True, capture_output=True, text=True).stdout)
    assert centre < 0.001 and none is None
    assert right == pytest.approx(0.2807, abs=0.001) and above == pytest.approx(right, abs=0.001)  # 100 pixels either way
