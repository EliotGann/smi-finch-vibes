"""The notes control: what the IOC shows, what Finch asks the worker to record, and what is said when that fails."""

import asyncio
import json
from types import SimpleNamespace

import numpy as np
import pytest

from acquire import addresses, notes
from acquire.commissioning import Refused, Rejected
from acquire.service import Acquisition
from acquire.shared_redis import redis_client  # noqa: F401 - the service imports it; nothing here connects
from acquire.user_controls import UserControls

NOW = 1_800_000_000.0
RECENT = [dict(n=5, time=NOW - 60, who="AB", text="the film delaminated now"), dict(n=4, time=NOW - 900, who="", text="syringe pump started")]


def waveform(text):
    return np.frombuffer(text.encode(), dtype=np.uint8).copy()


def ioc(**changes):
    return {"note_beat": NOW - 3, "note_condition": waveform("-0.5 V"), "note_condition_info": waveform("since 31 Dec 10:25 by AB"),
            "note_recent": waveform(json.dumps(RECENT)), "note_pending": 2.0, **changes}


class Worker:
    """Answers function calls like the queue does, and says which functions it offers."""

    def __init__(self, offers=("note_set", "note_status"), failure=None):
        self.offers, self.failure, self.calls = offers, failure, []
        self.status = dict(manager_state="idle", re_state="idle", worker_environment_state="idle", worker_environment_exists=True, running_item_uid=None)

    async def read(self, path):
        if path == "functions/allowed":
            if self.offers is None:
                raise OSError("no such route")
            return dict(functions_allowed=dict.fromkeys(self.offers, {}))
        raise KeyError(path)

    async def get(self, path, body=None):
        assert path == "task/result"
        if self.failure:
            return dict(status="completed", result=dict(success=False, msg=self.failure))
        item = self.calls[-1]
        value = dict(recent=RECENT) if item["name"] == "note_status" else "remark 6 accepted"
        return dict(status="completed", result=dict(success=True, return_value=value))

    async def post(self, path, body):
        assert path == "function/execute"
        self.calls.append(body["item"] | dict(background=body["run_in_background"]))
        return dict(task_uid="t")


def rig(monkeypatch, worker=None, values=None, controls=True):
    worker = worker or Worker()
    backend = SimpleNamespace(controls=None, queue_controls=None, read=worker.read, state=dict(connected=True, re="idle", running_item=None))
    acq = Acquisition(backend, {})
    acq.store = SimpleNamespace(read=lambda db, *keys: [{"smi-md-start_datetime": 1, "smi-md-username": "AB"}.get(k) for k in keys])
    acq.controls = UserControls(backend, worker.get, worker.post) if controls else None
    monkeypatch.setitem(addresses.BOOK.table, "note_beat", "sim:beat")
    monkeypatch.setattr(notes, "read_values", lambda table: ioc() if values is None else values)
    monkeypatch.setattr(notes.time, "time", lambda: NOW)
    sleep = asyncio.sleep
    monkeypatch.setattr("acquire.user_controls.asyncio.sleep", lambda s: sleep(0))
    return acq, worker


def run(work):
    return asyncio.run(work)


@pytest.mark.parametrize("raw, text", [
    ("héllo", "héllo"), (waveform("héllo"), "héllo"), (list(waveform("ab")) + [0, 0, 99], "ab"), ("ab\0cd", "ab"),
    (np.frombuffer("é".encode(), dtype=np.int8), "é"), (np.zeros(5, dtype=np.uint8), ""), (65, "A"), (None, None), (["x"], None)])
def test_text_comes_out_of_a_waveform_however_it_arrives(raw, text):
    assert notes.text_of(raw) == text


def test_the_ioc_is_there_while_its_clock_is_recent():
    here = notes.snapshot(ioc(), NOW)
    assert here == dict(condition="-0.5 V", info="since 31 Dec 10:25 by AB", recent=RECENT, pending=2)
    assert notes.snapshot(ioc(note_beat=NOW - 31), NOW) is None
    assert notes.snapshot(ioc(note_beat=None), NOW) is None
    assert notes.snapshot({}, NOW) is None
    assert notes.snapshot(ioc(note_condition=None, note_condition_info=None, note_pending=None, note_recent=None), NOW) == dict(condition="", info="", recent=[], pending=None)


def test_the_iocs_own_list_says_t_for_the_time():
    listed = json.dumps([dict(n=5, t=NOW - 60, who="AB", text="film"), dict(n=4, time=NOW - 90, who="", text="pump")])
    assert notes.snapshot(ioc(note_recent=waveform(listed)), NOW)["recent"] == [
        dict(n=5, time=NOW - 60, who="AB", text="film"), dict(n=4, time=NOW - 90, who="", text="pump")]


@pytest.mark.parametrize("cut", ['[{"n": 5, "time": 1, "who": "A", "te', "{}", '[{"n": "x"}]', "[1]"])
def test_remarks_that_cannot_be_read_are_not_guessed(cut):
    assert notes.snapshot(ioc(note_recent=waveform(cut)), NOW)["recent"] is None


@pytest.mark.parametrize("state, where", [
    (dict(connected=True, re="idle"), "next"),
    (dict(connected=True, re="running"), "either"),
    (dict(connected=False), "either"),
    (dict(connected=True, re="running", running_item=dict(name="acquire_from_spec", data=True)), "scan"),
    (dict(connected=True, re="running", running_item=dict(name="count", data=True)), "scan"),
    (dict(connected=True, re="paused", running_item=dict(name="acquire_from_spec", data=True)), "scan"),
    (dict(connected=True, re="running", running_item=dict(name="align_sample", data=False)), "next"),
    (dict(connected=True, re="running", running_item=dict(name="align_sample", data=True)), "next"),
    (dict(connected=True, re="running", running_item=dict(name="setup_scan", data=True)), "next"),
    (dict(connected=True, re="running", running_item=dict(name="quickalign_x", data=True)), "next"),
    (dict(connected=True, re="running", running_item=dict(name="load_sample", data=False)), "next"),
    (dict(connected=True, re="running", running_item=dict(name="camera_snapshot", data=True)), "next"),
    (dict(connected=True, re="running", running_item=dict(name="rel_scan", data=True)), "either")])
def test_a_remark_goes_to_the_scan_that_runs_or_waits_for_the_next(state, where):
    assert notes.keeps(state) == where


def test_the_state_for_the_control(monkeypatch):
    acq, _ = rig(monkeypatch)
    state = run(acq.get("note-state", {}))
    assert state == dict(set_up=True, ioc=True, worker=True, usable=True, condition=dict(text="-0.5 V", info="since 31 Dec 10:25 by AB"),
                         recent=RECENT, recent_unreadable=False, pending=2, keeps="next", limits=dict(remark=400, condition=200))


def test_without_the_ioc_nothing_fails(monkeypatch):
    acq, _ = rig(monkeypatch, values={})
    state = run(acq.get("note-state", {}))
    assert state["ioc"] is False and state["usable"] is False and state["condition"] is None and state["recent"] is None and state["pending"] is None
    monkeypatch.setattr(notes, "read_values", lambda table: 1 / 0)
    acq.notes.read_at = -1e9
    assert run(acq.get("note-state", {}))["ioc"] is False


def test_without_addresses_the_control_is_not_set_up(monkeypatch):
    acq, _ = rig(monkeypatch)
    del addresses.BOOK.table["note_beat"]
    monkeypatch.setattr(notes, "read_values", lambda table: {})
    assert run(acq.get("note-state", {}))["set_up"] is False


@pytest.mark.parametrize("offers, worker, usable", [(("shutter_open_now",), False, False), (None, None, True)])
def test_a_worker_without_the_function_is_told_apart_from_one_that_cannot_be_asked(monkeypatch, offers, worker, usable):
    acq, _ = rig(monkeypatch, Worker(offers))
    state = run(acq.get("note-state", {}))
    assert state["worker"] is worker and state["usable"] is usable


def test_the_list_is_asked_of_the_worker_when_the_waveform_is_cut(monkeypatch):
    acq, worker = rig(monkeypatch, values=ioc(note_recent=waveform('[{"n": 5, "ti')))
    state = run(acq.get("note-state", {}))
    assert state["recent"] == RECENT and state["recent_unreadable"] is False and [c["name"] for c in worker.calls] == ["note_status"]
    acq, worker = rig(monkeypatch, Worker(("note_set",), failure="boom"), values=ioc(note_recent=waveform("[")))
    assert run(acq.get("note-state", {}))["recent_unreadable"] is True


def test_the_ioc_is_read_every_two_seconds_at_most(monkeypatch):
    acq, _ = rig(monkeypatch)
    reads = []
    monkeypatch.setattr(notes, "read_values", lambda table: reads.append(1) or ioc())
    for _ in range(5):
        run(acq.get("note-state", {}))
    assert len(reads) == 1


def test_a_remark_is_sent_to_the_worker_with_the_name_of_who_is_logged_in(monkeypatch):
    acq, worker = rig(monkeypatch)
    reply = run(acq.post("note", dict(text="  film delaminated  ", kind="remark")))
    assert reply == dict(message="remark 6 accepted", cut=False)
    assert worker.calls == [dict(item_type="function", name="note_set", kwargs=dict(text="film delaminated", kind="remark", who="AB"), background=True)]


def test_a_condition_is_set_and_ended_with_empty_text(monkeypatch):
    acq, worker = rig(monkeypatch)
    run(acq.post("note", dict(text="-0.5 V", kind="condition")))
    run(acq.post("note", dict(text="", kind="condition")))
    assert [c["kwargs"]["text"] for c in worker.calls] == ["-0.5 V", ""] and {c["kwargs"]["kind"] for c in worker.calls} == {"condition"}


@pytest.mark.parametrize("body, why", [
    (dict(text="  ", kind="remark"), "Type the remark first"), (dict(text=None), "Choose"), (dict(text="x", kind="story"), "Choose"),
    (dict(text="é" * 201, kind="remark"), "Too long"), (dict(text="x" * 401), "Too long"), (dict(text="x" * 201, kind="condition"), "Too long"),
    (dict(text="a\0b"), "Choose")])
def test_text_that_cannot_be_recorded_is_refused_before_the_worker_hears_of_it(monkeypatch, body, why):
    acq, worker = rig(monkeypatch)
    with pytest.raises(Refused, match=why):
        run(acq.post("note", body))
    assert not worker.calls


def test_the_longest_texts_are_accepted(monkeypatch):
    acq, worker = rig(monkeypatch)
    run(acq.post("note", dict(text="é" * 200)))
    run(acq.post("note", dict(text="x" * 200, kind="condition")))
    assert len(worker.calls) == 2


def test_a_worker_without_the_function_is_not_called(monkeypatch):
    acq, worker = rig(monkeypatch, Worker(("shutter_open_now",)))
    with pytest.raises(Refused, match="cannot take notes yet, so nothing was recorded"):
        run(acq.post("note", dict(text="x")))
    assert not worker.calls


def test_without_the_queue_connection_nothing_is_sent(monkeypatch):
    acq, _ = rig(monkeypatch, controls=False)
    assert run(acq.get("note-state", {}))["usable"] is False
    with pytest.raises(Refused, match="nothing was recorded"):
        run(acq.post("note", dict(text="x")))


@pytest.mark.parametrize("failure, said", [
    ("ValueError: the notes IOC is away, nothing was recorded", "The notes recorder is away, so nothing was recorded"),
    ("something odd", "Not recorded: something odd")])
def test_a_failure_of_the_worker_says_that_it_was_not_recorded(monkeypatch, failure, said):
    acq, _ = rig(monkeypatch, Worker(failure=failure))
    with pytest.raises(Refused) as caught:
        run(acq.post("note", dict(text="x")))
    assert str(caught.value) == said


def test_no_answer_in_time_does_not_say_that_it_failed(monkeypatch):
    acq, worker = rig(monkeypatch)

    async def forever(path, body=None):
        return dict(status="running")
    clock = iter(range(0, 1000, 15))
    monkeypatch.setattr("acquire.user_controls.time.monotonic", lambda: next(clock))
    worker.get = forever
    acq.controls = UserControls(acq.backend, forever, worker.post)
    with pytest.raises(Refused, match="not known whether this was recorded"):
        run(acq.post("note", dict(text="x")))


def test_a_rejected_call_is_not_recorded(monkeypatch):
    acq, worker = rig(monkeypatch)

    async def refuse(path, body):
        raise Rejected("HTTP 400: request rejected")
    acq.controls = UserControls(acq.backend, worker.get, refuse)
    with pytest.raises(Refused, match="Not recorded: HTTP 400"):
        run(acq.post("note", dict(text="x")))
