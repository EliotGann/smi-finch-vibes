"""Before Start: how many positions nobody looked at, the tour through the bars, and a stop at the first film of each."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from acquire import night_check
from acquire.commissioning import Refused
from acquire.planner import Measurement, measure_bars

NAMES = {"a": "Bar A", "b": "Bar B", "c": "Bar C"}


def rig(states, caps=None):
    chosen = [dict(id=f"{h}{i}", holder_id=h, updated=1.0, name=f"{h.upper()}{i}") for h in "abc" for i in (1, 2)]
    plan = measure_bars(Measurement(samples=chosen, exposure=1.0, q="saxs"), 1e4, mounted="a", bars=NAMES, exchange=True, places=dict(a=1, b=2, c=3), energy_now=16000.0)
    items = [dict(i, item_uid=f"u{n}") for n, i in enumerate(plan["items"])]
    rows = [(s["id"], s["name"], s["holder_id"], NAMES[s["holder_id"]], states[s["holder_id"]]) for s in chosen]
    controls = SimpleNamespace(caps=caps or dict(plans=["exchange_holder", "load_sample", "wait_for_go"], wait_timeout="timeout_s"))
    backend = SimpleNamespace(get=AsyncMock(return_value=dict(items=items)), read=AsyncMock(return_value=dict(plan_queue_uid="q1")), controls=controls)
    return SimpleNamespace(backend=backend, samples=lambda: SimpleNamespace(looked_at=lambda ids: [r for r in rows if r[0] in ids]), add_batch=AsyncMock()), items


def test_the_question_at_start_counts_what_nobody_looked_at():
    acq, items = rig(dict(a="seen", b="worked", c="taken"))
    found = asyncio.run(night_check.summary(acq))
    assert (found["positions"], found["never"], found["worked"], found["taken"]) == (6, 4, 2, 2)
    assert [(b["name"], b["unseen"], b["total"]) for b in found["bars"]] == [("Bar B", 2, 2), ("Bar C", 2, 2)]
    assert found["exchanges"] == 2 and found["stops"] == 0 and found["tour"] == dict(exchanges=3, seconds=540)  # B, C, and back to A
    assert found["can_wait"] and found["can_time_out"]


def test_a_tour_visits_each_bar_with_unseen_positions_and_goes_back_to_the_bar_the_queue_starts_with():
    acq, items = rig(dict(a="worked", b="seen", c="worked"))
    done = asyncio.run(night_check.tour(acq, "q1"))
    steps = acq.add_batch.await_args.args[0]
    assert acq.add_batch.await_args.args[0]["pos"] == "front" and done["bars"] == 2
    kinds = [(s["name"], s["args"][0] if s.get("args") else None) for s in steps["items"]]
    assert kinds == [("load_sample", "a"), ("queue_stop", None), ("exchange_holder", "c"), ("load_sample", "c"), ("queue_stop", None), ("exchange_holder", "a")]
    with pytest.raises(Refused, match="queue changed"):
        asyncio.run(night_check.tour(acq, "old"))
    quiet, _ = rig(dict(a="seen", b="seen", c="seen"))
    with pytest.raises(Refused, match="nothing to look at"):
        asyncio.run(night_check.tour(quiet, "q1"))


def test_a_stop_at_the_first_film_waits_for_go_and_goes_on_by_itself_only_if_the_worker_can():
    acq, items = rig(dict(a="seen", b="worked", c="worked"))
    asyncio.run(night_check.stops(acq, "q1", 600))
    batches = [c.args[0] for c in acq.add_batch.await_args_list]
    assert len(batches) == 2 and all(b["items"][1]["name"] == "wait_for_go" and b["items"][1]["kwargs"] == dict(timeout_s=600) for b in batches)
    assert batches[0]["before_uid"] in {i["item_uid"] for i in items} and batches[0]["items"][0]["name"] == "load_sample"
    old, _ = rig(dict(a="seen", b="worked", c="seen"), caps=dict(plans=["exchange_holder", "load_sample", "wait_for_go"]))
    asyncio.run(night_check.stops(old, "q1", 600))
    assert old.add_batch.await_args.args[0]["items"][1] == dict(item_type="plan", name="wait_for_go", args=[old.add_batch.await_args.args[0]["items"][1]["args"][0]])
    bare, _ = rig(dict(a="seen", b="worked", c="seen"), caps=dict(plans=["exchange_holder", "load_sample"]))
    asyncio.run(night_check.stops(bare, "q1", 600))
    assert bare.add_batch.await_args.args[0]["items"][1] == dict(item_type="instruction", name="queue_stop")


def test_a_bar_goes_next_after_the_film_that_runs_and_the_bar_that_runs_comes_back_after_it():
    acq, items = rig(dict(a="seen", b="seen", c="seen"))
    queue = SimpleNamespace(edit=AsyncMock(return_value="Moved."))
    acq.backend.queue_controls = queue
    after = []

    async def add_batch(body):
        first = next(i for i in items if i["item_uid"] == body["before_uid"])
        at = items.index(first)
        items.insert(at, dict(body["items"][0], item_uid="new"))
        after.append(body)
    acq.add_batch = add_batch
    blocks = [b for b in asyncio.run(night_check.read(acq))[1] if b["holder_id"]]
    cs = next(b for b in blocks if b["holder_id"] == "c")
    reply = asyncio.run(night_check.bar_now(acq, "q1", cs["uids"]))
    assert reply["message"] == "Moved." and after[0]["items"][0]["args"] == ["a"] and after[0]["before_uid"] == "u0"
    queue.edit.assert_awaited_once()
    assert queue.edit.await_args.args[:2] == ("move", cs["uids"]) and queue.edit.await_args.kwargs["before"] == "new"
    with pytest.raises(Refused, match="queue changed"):
        asyncio.run(night_check.bar_now(acq, "q1", ["nope"]))
