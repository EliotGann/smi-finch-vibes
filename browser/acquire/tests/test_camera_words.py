"""The camera box says what to do, not the coordinates' complaint, when the top-down picture is broken after the bar was turned."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

import acquire


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_a_coordinate_complaint_is_said_in_plain_words_and_other_words_are_kept(tmp_path):
    (tmp_path / "words.mjs").write_text((Path(acquire.__file__).parent / "cameraWords.js").read_text())
    (tmp_path / "run.mjs").write_text("""
        import { pictureError } from './words.mjs';
        console.log(JSON.stringify(['x1 must be greater than or equal to x0', 'y1 must be greater than or equal to y0', 'Waiting for a fresh top-down frame.', '', undefined]
          .map((t) => pictureError(t)).concat(pictureError('x1 must be greater than or equal to x0', 'on-axis'))));""")
    out = json.loads(subprocess.run(["node", "run.mjs"], cwd=tmp_path, check=True, capture_output=True, text=True).stdout)
    plain = "The top-down box is empty or upside down after turning the bar. Draw it again."
    assert out == [plain, plain, "Waiting for a fresh top-down frame.", "", "", "The on-axis box is empty or upside down after turning the bar. Draw it again."]
    assert not any("x1" in t or "x0" in t for t in out)
