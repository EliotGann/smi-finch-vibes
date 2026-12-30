"""The time said before a calculation: a first guess, then what the last run on this computer took."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

import science


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_guess_then_last_run(tmp_path):
    (tmp_path / "estimate.mjs").write_text(Path(science.__file__).with_name("estimate.js").read_text())
    (tmp_path / "run.mjs").write_text("""
        const store = {};
        globalThis.localStorage = { getItem: (k) => store[k] ?? null, setItem: (k, v) => { store[k] = v; } };
        const { images, learn, perImage, seconds, words } = await import('./estimate.mjs');
        const both = { n_steps: 800, detectors: 'pil900KW, pil2M' }, waxs = { n_steps: 80, detectors: 'pil900KW' }, camera = { n_steps: 3, detectors: 'OAV_writing' };
        const guess = [images([both]), images([waxs, camera]), words(seconds([waxs])), words(seconds([both])), words(seconds([both, both, both, both, both, both]))];
        const learned = learn(110, [both]);
        const absurd = learn(5, [both]);
        console.log(JSON.stringify({ guess, learned, absurd, after: perImage(), next: words(seconds([both])), slow: words(seconds([waxs], 1.5)), hours: words(7200) }));""")
    out = json.loads(subprocess.run(["node", "run.mjs"], cwd=tmp_path, check=True, capture_output=True, text=True).stdout)
    assert out["guess"] == [1600, 83, "40 s", "10 min", "59 min"]
    assert out["learned"] == 0.0625 and out["absurd"] is None and abs(out["after"] - 0.0625) < 0.001
    assert out["next"] == "2 min" and out["slow"] == "3 min" and out["hours"] == "2.0 h"
