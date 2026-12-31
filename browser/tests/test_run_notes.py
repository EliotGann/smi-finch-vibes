"""The notes of a run, from its start document and its user_notes stream."""

import pandas as pd
import pytest

import run_notes

START = dict(user_notes=dict(
    condition=dict(text="-0.5 V", who="AB", time=1000.0),
    remarks=[dict(n=3, time=990.0, who="AB", text="started the syringe pump")], waiting=0))
TABLE = pd.DataFrame(dict(
    time=[1000.0, 1010.0, 1020.0, 1030.0], note_condition=["-0.5 V", "-0.5 V", "-0.8 V", ""], note_condition_who=["AB", "AB", "CD", "CD"],
    note_remark=["", "film delaminated now", "", ""], note_remark_who=["", "CD", "", ""], note_remark_n=[0, 4, 0, 0],
    ts_note_condition=[1000.0, 1000.0, 1019.5, 1029.0], ts_note_remark=[0.0, 1009.0, 0.0, 0.0]))


def test_a_run_without_notes_has_none():
    assert run_notes.read(dict(sample_name="a")) is None
    assert run_notes.read(dict(user_notes=dict(condition=None, remarks=[]))) is None
    assert run_notes.read(dict(user_notes=False)) is None
    assert run_notes.read(None) is None


def test_the_condition_and_the_remarks_before_the_run_come_from_the_start_document():
    found = run_notes.read(START)
    assert found["condition"] == dict(text="-0.5 V", who="AB", time=1000.0, n=None)
    assert found["before"] == [dict(text="started the syringe pump", who="AB", time=990.0, n=3)]
    assert found["during"] == [] and found["changes"] == []


def test_what_was_typed_while_the_run_ran_comes_from_the_stream_with_its_time():
    found = run_notes.read(START, TABLE)
    assert found["during"] == [dict(text="film delaminated now", who="CD", time=1009.0, n=4)]
    assert found["changes"] == [dict(text="-0.8 V", who="CD", time=1019.5), dict(text="", who="CD", time=1029.0)]


def test_a_run_whose_notes_are_only_in_the_stream_is_shown():
    found = run_notes.read(dict(user_notes=dict(condition=None, remarks=[])), TABLE)
    assert found["condition"] is None and len(found["during"]) == 1


def test_odd_values_do_not_break_it():
    odd = pd.DataFrame(dict(time=[1.0, float("nan")], note_condition=["a", None], note_remark=[b"hi", float("nan")], note_remark_who=[b"x", None]))
    found = run_notes.read(dict(user_notes=dict(condition=dict(text="a"), remarks=[dict(text=3), "x", None])), odd)
    assert found["during"] == [dict(text="hi", who="x", time=1.0, n=None)]
    assert found["changes"] == [dict(text="", who="", time=None)]
    assert found["condition"]["time"] is None and found["before"] == []


def test_a_dataset_is_read_like_a_table():
    xarray = pytest.importorskip("xarray")
    data = xarray.Dataset({k: ("dim_0", v) for k, v in TABLE.to_dict("list").items()})
    assert run_notes.read(START, data) == run_notes.read(START, TABLE)


def test_the_stream_is_read_only_when_the_run_has_it():
    class Tb:
        def __init__(self, names):
            self.names, self.read = names, []

        def stream_names(self, run):
            return self.names

        def stream_fields_fast(self, run, stream):
            self.read.append(stream)
            return {}, TABLE

    class Run:
        metadata = dict(start=START)

    plain = Tb(["primary"])
    assert run_notes.of_run(Run, plain)["during"] == [] and not plain.read
    with_notes = Tb(["primary", "user_notes"])
    assert len(run_notes.of_run(Run, with_notes)["during"]) == 1 and with_notes.read == ["user_notes"]


def test_what_a_real_tiled_gives(tmp_path):
    """Start document and the stream table as the TiledWriter keeps them, read the way the Analysis window reads other streams."""
    pytest.importorskip("tiled.server")
    pytest.importorskip("bluesky_tiled_plugins")
    tb = pytest.importorskip("tiled_browser")
    import bluesky.plan_stubs as bps
    from bluesky import RunEngine
    from bluesky_tiled_plugins import TiledWriter
    from ophyd import Signal
    from ophyd.sim import det
    from tiled.catalog import in_memory
    from tiled.client import Context, from_context
    from tiled.server.app import build_app

    signals = {k: Signal(name=k, value="") for k in ("note_condition", "note_condition_who", "note_remark", "note_remark_who")}
    signals["note_remark_n"] = Signal(name="note_remark_n", value=0)

    def change(**values):
        for key, (value, at) in values.items():
            signals[key].put(value, timestamp=at)

    def plan():
        yield from bps.open_run(dict(START))
        yield from bps.trigger_and_read([det])
        change(note_condition=("-0.5 V", 1000.0), note_condition_who=("AB", 1000.0))
        for rows in (dict(), dict(note_remark=("film delaminated now", 1009.0), note_remark_who=("CD", 1009.0), note_remark_n=(4, 1009.0))):
            change(**rows)
            yield from bps.create(name="user_notes")
            for signal in signals.values():
                yield from bps.read(signal)
            yield from bps.save()
        yield from bps.close_run()

    catalog = in_memory(writable_storage=[str(tmp_path), f"sqlite:///{tmp_path}/t.db"])
    with Context.from_app(build_app(catalog)) as context:
        client = from_context(context)
        engine = RunEngine({})
        engine.subscribe(TiledWriter(client))
        engine(plan())
        found = run_notes.of_run(client[list(client)[0]], tb)
    assert found["condition"]["text"] == "-0.5 V" and found["before"][0]["text"] == "started the syringe pump"
    assert [(r["text"], r["who"], r["n"]) for r in found["during"]] == [("film delaminated now", "CD", 4)]
    assert found["during"][0]["time"] == 1009.0
