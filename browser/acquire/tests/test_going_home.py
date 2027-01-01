"""Going home: what is left over, the note that stays until it is read, and the steps in order."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from acquire import going_home
from acquire.commissioning import Refused
from acquire.tests.memory_redis import MemoryRedis


def test_what_is_left_over_counts_each_state_and_names_the_ones_that_went_wrong():
    samples = [dict(id=i, name=f"F{i}", holder_id="b", md={}) for i in range(1, 8)] + [dict(id="x", name="X", holder_id=None, md={}), dict(id="g", name="G", holder_id="b", md=dict(gone=1))]
    fates = {1: dict(outcome="completed"), 2: dict(outcome="failed"), 3: dict(outcome="stopped"), 4: dict(outcome="skipped")}
    found = going_home.left_over(samples, fates, {5})
    assert found["counts"] == {"done": 1, "failed": 1, "stopped": 1, "not aligned": 1, "waiting": 1, "never planned": 2}
    assert found["names"] == dict(failed=["F2"], stopped=["F3"], **{"not aligned": ["F4"]})


def test_a_note_stays_for_the_next_person_until_it_is_read_and_older_ones_are_kept():
    book = going_home.Handover(MemoryRedis())
    book.leave("Bar 4 is turned", "lee", dict(counts={}, names={}), ["Stop"])
    assert book.read()["note"]["read_by"] is None
    book.leave("Second", "ortiz", dict(counts={}, names={}), [])
    data = book.read()
    assert data["note"]["text"] == "Second" and [n["text"] for n in data["history"]] == ["Bar 4 is turned"]
    book.mark_read("chen")
    assert book.read()["note"]["read_by"] == "chen"
    book.mark_read("someone")  # the first reader stays
    assert book.read()["note"]["read_by"] == "chen"


def acquisition(statuses):
    book = going_home.Handover(MemoryRedis())
    calls = []

    async def read(path):
        return statuses.pop(0) if len(statuses) > 1 else statuses[0]

    async def call(name, **kw):
        calls.append(name)
    queue = SimpleNamespace(run=AsyncMock(return_value="Stops after this scan"))
    controls = SimpleNamespace(call=call)
    samples = SimpleNamespace(read=lambda: dict(samples=[dict(id="a", name="A", holder_id="b", md={})]), client=book.client)
    acq = SimpleNamespace(home=None, home_task=None, handover=lambda: book, samples=lambda: samples, controls=controls, store=None,
                          backend=SimpleNamespace(read=read, queue_controls=queue, state=dict(fates={}, waiting_ids=["a"])),
                          exchange_view=AsyncMock(return_value=dict(configured=False)))
    return acq, book, calls


def test_the_steps_come_in_order_and_the_shutter_closes_only_when_nothing_runs(monkeypatch):
    monkeypatch.setattr(going_home, "POLL", 0)
    monkeypatch.setattr(going_home, "who", AsyncMock(return_value="lee"))
    busy, idle = dict(running_item_uid="u", manager_state="executing_queue", items_in_queue=3), dict(running_item_uid=None, manager_state="idle", items_in_queue=3)
    acq, book, calls = acquisition([busy, busy, idle])

    async def go():
        reply = await going_home.act(acq, dict(action="go", stop="after", shutter=True, bar=False, note="Bar 4 is turned round"))
        assert reply["home"]["running"] and reply["note"]["text"] == "Bar 4 is turned round" and reply["unread"] == 1
        await acq.home_task
    asyncio.run(go())
    assert calls == ["shutter_close_now"] and acq.home["running"] is False and all(s["done"] for s in acq.home["steps"])
    acq.backend.queue_controls.run.assert_awaited_once_with("stop-after", "any")
    note = book.read()["note"]
    assert note["left"]["counts"] == {"waiting": 1} and note["steps"][-1].endswith("✓") and note["finished"]


def test_the_queue_that_runs_on_is_waited_for_and_a_second_press_is_refused(monkeypatch):
    monkeypatch.setattr(going_home, "POLL", 0)
    monkeypatch.setattr(going_home, "who", AsyncMock(return_value="lee"))
    acq, book, calls = acquisition([dict(running_item_uid=None, manager_state="idle", items_in_queue=2), dict(running_item_uid=None, manager_state="idle", items_in_queue=0)])

    async def go():
        await going_home.act(acq, dict(action="go", stop="run", shutter=True, note=""))
        with pytest.raises(Refused, match="under way"):
            await going_home.act(acq, dict(action="go", stop="run"))
        await acq.home_task
    asyncio.run(go())
    assert calls == ["shutter_close_now"]
    acq.backend.queue_controls.run.assert_not_awaited()


def test_the_bar_is_returned_when_the_exchanger_has_caught_up(monkeypatch):
    from acquire import exchanger
    monkeypatch.setattr(going_home, "POLL", 0)
    monkeypatch.setattr(going_home, "who", AsyncMock(return_value="lee"))
    refusals = [Refused("The photon shutter must be closed first"), Refused("The photon shutter must be closed first")]

    async def act(acq, body):
        if refusals:
            raise refusals.pop()
    monkeypatch.setattr(exchanger, "act", act)
    acq, book, calls = acquisition([dict(running_item_uid=None, manager_state="idle", items_in_queue=0)])

    async def go():
        await going_home.act(acq, dict(action="go", stop="run", shutter=False, bar=True, note=""))
        await acq.home_task
    asyncio.run(go())
    assert acq.home["steps"][-1]["done"] and not refusals


def test_going_home_takes_the_waits_for_go_away_first_or_says_that_they_stay(monkeypatch):
    from acquire import night_check
    monkeypatch.setattr(going_home, "POLL", 0)
    monkeypatch.setattr(going_home, "who", AsyncMock(return_value="lee"))
    release = AsyncMock(return_value=dict(message="3 waits removed."))
    monkeypatch.setattr(night_check, "release", release)
    acq, book, calls = acquisition([dict(running_item_uid=None, manager_state="idle", items_in_queue=0, plan_queue_uid="q9")])

    async def go(**body):
        await going_home.act(acq, {**dict(action="go", stop="run", shutter=True, note=""), **body})
        await acq.home_task
    asyncio.run(go(waits="skip", seconds=600))
    release.assert_awaited_once_with(acq, "q9", "skip", 600)
    assert [s["text"] for s in acq.home["steps"]][:3] == ["Let the night run, then stop", "3 waits removed", "Close the photon shutter"] and calls == ["shutter_close_now"]
    assert all(s["done"] for s in acq.home["steps"])
    release.reset_mock()
    asyncio.run(go(stop="after", waits="skip"))  # stopping after this film leaves the queue for the morning: nothing is taken out
    release.assert_not_awaited()
    with pytest.raises(Refused, match="Choose what the waits"):
        asyncio.run(going_home.act(acq, dict(action="go", stop="run", waits="maybe")))
