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
    return SimpleNamespace(backend=backend, samples=lambda: SimpleNamespace(looked_at=lambda ids: [r for r in rows if r[0] in ids]), add_batch=AsyncMock(), looks_asked=set()), items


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


def waiting_rig(caps=None, **more):
    """A queue with a look at the first film of each bar, as the stops make it."""
    chosen = [dict(id=f"{h}{i}", holder_id=h, updated=1.0, name=f"{h.upper()}{i}") for h in "abc" for i in (1, 2)]
    plan = measure_bars(Measurement(samples=chosen, exposure=30.0, q="saxs", check_first=True, **more), 1e4, mounted="a", bars=NAMES, exchange=True, places=dict(a=1, b=2, c=3), energy_now=16000.0, waitable=True)
    items = [dict(i, item_uid=f"u{n}") for n, i in enumerate(plan["items"])]
    controls = SimpleNamespace(caps=caps or dict(plans=["exchange_holder", "load_sample", "wait_for_go"], wait_timeout="timeout_s"), go=AsyncMock())
    posted, added = [], []
    queue = SimpleNamespace(post=AsyncMock(side_effect=lambda path, body: posted.append((path, body))), edit=AsyncMock(return_value="Moved."))
    acq = SimpleNamespace(backend=SimpleNamespace(get=AsyncMock(return_value=dict(items=items)), read=AsyncMock(return_value=dict(plan_queue_uid="q1")), controls=controls,
                                                   queue_controls=queue, state={}),
                          samples=lambda: SimpleNamespace(bars=lambda: dict(mounted="a", names=NAMES, places=dict(a=1, b=2, c=3))), controls=controls,
                          raw_batch=AsyncMock(side_effect=lambda body: added.append(body)), add_batch=AsyncMock(), looks_asked=set())
    return acq, items, posted, added


def test_the_waits_of_a_night_say_where_and_about_when_nobody_is_slow():
    acq, items, _, _ = waiting_rig()
    shown = asyncio.run(night_check.waits(acq))
    assert [w["bar"] for w in shown["waits"]] == ["Bar A", "Bar B", "Bar C"] and all(w["kind"] == "go" and w["look"] for w in shown["waits"])
    assert shown["waits"][1]["at"] - shown["waits"][0]["at"] >= 180 + 60  # an exchange and the films of the first bar
    assert shown["line"].startswith("It will wait at Bar A about ") and shown["line"].endswith("until somebody presses Go, and 2 more times later.")
    assert shown["can_time_out"] and shown["hand"] == 0


def test_going_home_can_take_the_waits_out_and_let_a_running_wait_go():
    acq, items, posted, _ = waiting_rig()
    acq.backend.state = dict(running_item=dict(waits=True))
    done = asyncio.run(night_check.release(acq, "q1", "skip"))
    assert done["changed"] == 3 and posted[0][0] == "queue/item/remove/batch" and len(posted[0][1]["uids"]) == 3
    acq.controls.go.assert_awaited_once()
    assert done["message"].startswith("3 waits removed; the wait that runs was let go")
    assert {i["item_uid"] for i in items if i["name"] == "wait_for_go"} == set(posted[0][1]["uids"])


def test_the_waits_can_end_by_themselves_after_ten_minutes_only_if_the_worker_can():
    acq, items, posted, added = waiting_rig()
    asyncio.run(night_check.release(acq, "q1", "time", 600))
    assert len(added) == 3 and all(b["items"][0]["name"] == "wait_for_go" and b["items"][0]["kwargs"] == dict(timeout_s=600) for b in added)
    assert len(posted[0][1]["uids"]) == 3
    old, _, posted, added = waiting_rig(caps=dict(plans=["exchange_holder", "load_sample", "wait_for_go"]))
    with pytest.raises(Refused, match="cannot go on by itself"):
        asyncio.run(night_check.release(old, "q1", "time", 600))
    assert not added and not posted
    assert asyncio.run(night_check.release(old, "q1", "leave"))["message"].startswith("The waits stay")
    assert not posted


def test_a_stop_that_is_a_change_of_bar_by_hand_is_not_something_going_home_can_cancel():
    acq, items, posted, _ = waiting_rig()
    hand = dict(item_type="instruction", name="queue_stop", item_uid="hand")
    items.insert(next(n for n, i in enumerate(items) if i["name"] == "shclose"), hand)
    shown = asyncio.run(night_check.waits(acq))
    assert shown["hand"] == 1
    asyncio.run(night_check.release(acq, "q1", "skip"))
    assert "hand" not in posted[0][1]["uids"] and len(posted[0][1]["uids"]) == 3


def test_the_dry_run_lists_what_could_stop_the_night_and_is_green_only_without_a_stop():
    acq, items, _, _ = waiting_rig()
    acq.backend.controls.caps = dict(plans=["exchange_holder", "load_sample", "wait_for_go"], wait_timeout="")
    acq.samples = lambda: SimpleNamespace(bars=lambda: dict(mounted="a", names=NAMES, places=dict(a=1, b=2, c=3)),
                                          looked_at=lambda ids: [(i, i.upper(), i[0], NAMES[i[0]], "worked") for i in ids])
    acq.beamline_state = AsyncMock(return_value=dict(shutters=dict(photon="open"), ring_current=400))
    acq.exchange_view = AsyncMock(return_value=dict(configured=True, stage_confirmed=True, on_stage=dict(kind="bar", text="Bar A is on the stage (place 1), as the exchanger measured."), places=[], safe=dict(level="ok", text="ok"), homing=None))
    acq.bookmarks = None
    found = asyncio.run(night_check.check(acq))
    by = {}
    for line in found["lines"]:
        by.setdefault(line["label"], []).append(line)
    assert by["Photon shutter"][0]["level"] == "ok" and by["Bar on the stage"][0]["level"] == "ok" and by["Bars in places"][0]["level"] == "ok"
    assert [w["level"] for w in by["Wait for a person"]] == ["stop"] * 3 and by["Positions"][0]["level"] == "warn"
    assert found["stops"] == 3 and not found["green"] and found["headline"] == "3 things will stop this night."
    acq.exchange_view.return_value = dict(configured=True, stage_confirmed=False, on_stage=dict(kind="unknown", text="Nobody knows which bar is on the stage."), places=[], safe=dict(level="bad", text="Not safe to run: x"), homing=dict(pending=True))
    bad = asyncio.run(night_check.check(acq))
    assert {line["label"] for line in bad["lines"] if line["level"] == "stop"} >= {"Bar on the stage", "Special stage", "Homing"}
    clean, _, _, _ = waiting_rig()
    shown = asyncio.run(night_check.release(clean, "q1", "skip"))
    assert shown["changed"] == 3
