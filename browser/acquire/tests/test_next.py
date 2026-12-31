"""The line "Next:" leads through a normal experiment."""

import json
from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_what_comes_next(tmp_path):
    (tmp_path / "next.mjs").write_text((Path(__file__).parents[1] / "whatNext.js").read_text())
    ready = dict(page="Camera", idle=True, waiting=0, chamber="pumped", samples=8, bar="Bar 1", listed=4, placed=4, unsure=0, left=4, problems=0)
    cases = [  # what differs from ready, where the button leads
        ({}, "measure"),
        (dict(page="Experiment"), None),
        (dict(samples=0, bar=None, listed=0, placed=0, left=0), "Samples"),
        (dict(bar=None, listed=0, placed=0, left=0), "Samples"),
        (dict(chamber="vented"), "Environment"),
        (dict(chamber="vented", page="Environment"), "nothing"),
        (dict(chamber="pumping", placed=1, left=1, page="Environment"), "place"),
        (dict(placed=1, left=1), "place"),
        (dict(chamber="pumping", placed=1, left=1, idle=False, page="Experiment"), "place"),
        (dict(chamber="unknown"), "measure"),
        (dict(left=2, problems=1), "QueueServer"),
        (dict(left=0, problems=1, page="QueueServer"), None),
        (dict(unsure=2), "check"),
        (dict(left=0), "analysis"),
        (dict(waiting=3), "QueueServer"),
        (dict(waiting=3, page="QueueServer"), "nothing"),
        (dict(idle=False), None),
        (dict(idle=False, paused=True), "nothing"),
    ]
    (tmp_path / "run.mjs").write_text("import { nextStep } from './next.mjs';\nconst cases = " + json.dumps([dict(ready, **c) for c, _ in cases])
                                      + ";\nconsole.log(JSON.stringify(cases.map((c) => nextStep(c)).map((s) => s && (s.go || 'nothing'))));\n")
    out = json.loads(subprocess.run(["node", "run.mjs"], cwd=tmp_path, check=True, capture_output=True, text=True).stdout)
    assert out == [go for _, go in cases]
