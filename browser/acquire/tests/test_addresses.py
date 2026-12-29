import json
from pathlib import Path
import re
import subprocess

import pytest

from acquire import addresses, settings, settings_tool
from acquire.addresses import Book, check
from test_settings import Redis

ROOT = Path(__file__).resolve().parents[3]
# Assembled here so that this file does not match itself.
PV = re.compile("|".join(["X" + r"F:\d", "S" + r"R[:-](C\d|OPS|HLA|EPS|BI)", "F" + r"E:C\d"]))
ADDRESS = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
LOCAL = {"127.0.0.1", "0.0.0.0"}


def test_no_beamline_address_is_in_the_repository():
    names = subprocess.run(["git", "-c", "safe.directory=*", "ls-files", "-co", "--exclude-standard"], cwd=ROOT,
                           capture_output=True, text=True, check=True).stdout.splitlines()
    found = []
    for name in names:
        path = ROOT / name
        if path.suffix in (".lock", ".png", ".ico", ".svg") or "lock" in path.name or not path.is_file():
            continue
        for number, line in enumerate(path.read_text(errors="ignore").splitlines(), 1):
            drawing = " d=" in line or "sha" in line
            if PV.search(line) or (not drawing and set(ADDRESS.findall(line)) - LOCAL):
                found.append(f"{name}:{number}")
    assert not found


def test_a_table_must_be_complete_and_plain(book):
    assert check(book) is book
    for change in ({"bragg": ""}, {"bragg": "a b"}, {"bragg": None}, {"foil": "x"}, {"extra": "x"}):
        with pytest.raises(ValueError):
            check({**book, **change})
    with pytest.raises(ValueError, match="Missing: bragg"):
        check({k: v for k, v in book.items() if k != "bragg"})


def test_missing_or_unreachable_addresses_are_unknown_not_fatal(book):
    def refuse(db):
        raise ConnectionError
    assert Book(refuse).get("bragg") is None and Book(lambda db: Redis()).missing
    redis = Redis()
    redis.set(addresses.KEY, json.dumps(book))
    assert Book(lambda db: redis).get("bragg") == "sim:bragg"


def test_import_keeps_the_old_table_and_export_restores_everything(book, tmp_path):
    redis, path = Redis(), tmp_path / "in.json"
    path.write_text(json.dumps(dict(addresses=book)))
    settings_tool.load(redis, path)
    path.write_text(json.dumps(dict(addresses={**book, "bragg": "new"})))
    settings_tool.load(redis, path)
    assert json.loads(redis.data[addresses.KEY + ".previous"])["bragg"] == "sim:bragg"
    redis.set(settings.KEY, json.dumps(dict(version=1, microscope={})))
    settings_tool.save(redis, tmp_path / "out.json")
    other = Redis()
    settings_tool.load(other, tmp_path / "out.json")
    assert {k: json.loads(v) for k, v in other.data.items()} == {
        k: json.loads(v) for k, v in redis.data.items() if not k.endswith(".previous")}
    with pytest.raises(FileExistsError):
        settings_tool.save(redis, tmp_path / "out.json")
    path.write_text(json.dumps(dict(addresses={"bragg": "x"})))
    before = dict(redis.data)
    with pytest.raises(ValueError):
        settings_tool.load(redis, path)
    assert redis.data == before
