"""Scan numbers pasted or copied, and finding their runs in one question."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

import catalog
import science


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_numbers_are_read_and_written(tmp_path):
    (tmp_path / "numbers.mjs").write_text(Path(science.__file__).with_name("scanNumbers.js").read_text())
    (tmp_path / "run.mjs").write_text("""
        import { parseNumbers, writeNumbers } from './numbers.mjs';
        const text = '1146050-1146052, #1146060 1146051;x 7–8\\n9 5-3 1-9999';
        console.log(JSON.stringify({ read: parseNumbers(text), long: parseNumbers('1-499').numbers.length,
          written: writeNumbers([9, 7, 8, 12, 1, 2, 7, 20, 21, 22, 23]), none: parseNumbers('  ') }));""")
    out = json.loads(subprocess.run(["node", "run.mjs"], cwd=tmp_path, check=True, capture_output=True, text=True).stdout)
    assert out["read"]["numbers"] == [1146050, 1146051, 1146052, 1146060, 7, 8, 9]  # no number twice, in the order given
    assert out["read"]["bad"] == ["x", "5-3", "1-9999"] and out["long"] == 499
    assert out["written"] == "1, 2, 7-9, 12, 20-23" and out["none"] == {"numbers": [], "bad": []}


def test_many_numbers_are_one_question(monkeypatch):
    asked = []

    class Catalog:
        def search(self, query):
            asked.append(query)
            return self

    monkeypatch.setattr(catalog, "page", lambda node, filters, offset, limit: ["row"] if node is not None else [])
    assert catalog.find(Catalog(), [1146050, "1146051", 1146052]) == ["row"]
    assert len(asked) == 1 and asked[0].key == "scan_id" and asked[0].value == [1146050, 1146051, 1146052]
