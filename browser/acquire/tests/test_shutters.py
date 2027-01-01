"""An exchange needs the photon shutter closed, scans need it open: the steps stay with the exchange whatever is moved, removed or added."""

import asyncio
import itertools
from types import SimpleNamespace
from unittest.mock import AsyncMock

from acquire import shutters
from acquire.describe import describe
from acquire.fates import blocks_of
from acquire.planner import Measurement, measure_bars
from acquire.service import Acquisition

NAMES = {"a": "Bar A", "b": "Bar B", "c": "Bar C", "d": "Bar D"}
PLACES = dict(a=1, b=2, c=3, d=4)


def night(open_shutter=True, close_shutter=True, order=None):
    chosen = [dict(id=f"{h}{i}", holder_id=h, updated=1.0, name=f"{h.upper()}{i}") for h in "abcd" for i in (1, 2)]
    ask = Measurement(samples=chosen, exposure=1.0, q="saxs", open_shutter=open_shutter, close_shutter=close_shutter, **({"bars_order": order} if order else {}))
    plan = measure_bars(ask, 1e4, mounted="a", bars=NAMES, exchange=True, places=PLACES, energy_now=16000.0)
    return [dict(i, item_uid=f"u{n}") for n, i in enumerate(plan["items"])]


def names(items):
    return [i["name"] for i in items]


def reorder(items, order):
    """What Next, up and down do: the blocks of bars change places, the tidying up at the end stays."""
    blocks = blocks_of(items, [describe(i) for i in items])
    by_uid = {i["item_uid"]: i for i in items}
    used = {u for b in blocks for u in b["uids"]}
    tail = [i for i in items if i["item_uid"] not in used]
    return [by_uid[u] for n in order for u in blocks[n]["uids"]] + tail


def test_every_exchange_of_a_plan_has_its_own_close_step_before_and_open_step_after_it():
    items = night()
    for n, item in enumerate(items):
        if item["name"] == "exchange_holder":
            assert names(items[n - 1:n + 2]) == ["shclose", "exchange_holder", "shopen"]
    assert names(items)[-1] == "shclose" and shutters.problems(items, "open") == []
    assert shutters.mend(items) == []


def test_even_a_plan_that_does_not_touch_the_shutter_closes_it_for_an_exchange_and_opens_it_after():
    items = night(open_shutter=False, close_shutter=False)
    assert names(items).count("shclose") == 3 and names(items).count("shopen") == 3 and names(items)[0] != "shopen"
    assert shutters.problems(items, "open") == []


def test_the_bars_can_be_put_in_any_order_and_the_shutter_is_right_each_time():
    items = night()
    blocks = blocks_of(items, [describe(i) for i in items])
    assert len(blocks) == 4 and all(names([i for i in items if i["item_uid"] in b["uids"]])[:3] == ["shclose", "exchange_holder", "shopen"] for b in blocks[1:])
    for order in itertools.permutations(range(1, 4)):
        moved = reorder(items, [0, *order])
        assert shutters.problems(moved, "open") == [] and shutters.mend(moved) == [], order
        assert names(moved)[-1] == "shclose"  # the end of the night is still the end


def test_a_bar_that_is_left_out_takes_its_own_shutter_steps_and_nobody_else_s():
    items = night()
    blocks = blocks_of(items, [describe(i) for i in items])
    gone = set(blocks[2]["uids"])
    kept = [i for i in items if i["item_uid"] not in gone]
    assert shutters.problems(kept, "open") == [] and shutters.mend(kept) == []


def test_steps_that_lost_their_shutter_get_it_back_directly_before_and_after_the_exchange():
    items = [dict(i) for i in night() if i["name"] not in ("shclose", "shopen")]
    fixes = shutters.mend(items)
    assert names([f["item"] for f in fixes]) == ["shclose", "shopen"] * 3
    by = {i["item_uid"]: n for n, i in enumerate(items)}
    assert all(items[by[f["before"]]]["name"] == "exchange_holder" for f in fixes if f["item"]["name"] == "shclose")
    assert all(items[by[f["before"]] - 1]["name"] == "exchange_holder" for f in fixes if f["item"]["name"] == "shopen")


def test_an_exchange_that_ends_the_night_does_not_open_the_shutter_behind_it():
    items = [dict(item_type="plan", name="exchange_holder", args=["b"], item_uid="x")]
    assert names([f["item"] for f in shutters.mend(items)]) == ["shclose"]


def test_a_queue_is_refused_in_words_for_an_exchange_with_the_shutter_open_and_scans_behind_a_closed_one():
    scan = dict(item_type="plan", name="acquire_from_spec", args=[dict(name="F1", axes=[], exposure_s=1, md=dict(sample_id="a1"))], item_uid="s")
    exchange = dict(item_type="plan", name="exchange_holder", args=["b"], item_uid="e")
    assert "photon shutter may be open" in shutters.problems([exchange], "open")[0]["text"]
    assert shutters.problems([exchange], "closed") == []
    closed = shutters.problems([dict(name="shclose", item_uid="c"), scan])
    assert closed[0]["level"] == "stop" and "behind a closed photon shutter" in closed[0]["text"]
    now = shutters.problems([scan], "closed")
    assert now[0]["level"] == "warn" and "closed now" in now[0]["text"]
    assert shutters.problems([dict(name="shclose", item_uid="c"), dict(name="shopen", item_uid="o"), scan]) == []


def queue_of(items):
    posted = []

    async def raw(body):
        posted.append(body)
        at = next((n for n, i in enumerate(items) if i["item_uid"] == body.get("before_uid")), len(items))
        items[at:at] = [dict(i, item_uid=f"n{len(posted)}{k}") for k, i in enumerate(body["items"])]

    acq = SimpleNamespace(raw_batch=raw, backend=SimpleNamespace(queue_controls=object(), get=AsyncMock(side_effect=lambda path, *a: dict(items=items))))
    acq.mend = lambda: Acquisition.mend(acq)
    acq.add_mended = lambda body: Acquisition.add_mended(acq, body)
    return acq, posted


def test_steps_that_are_added_behind_get_their_shutter_steps_in_the_same_go():
    items = night()
    acq, posted = queue_of(items)
    asyncio.run(acq.add_mended({"items": [dict(item_type="plan", name="exchange_holder", args=["d"]), dict(item_type="plan", name="acquire_from_spec", args=[dict(name="F1", axes=[], exposure_s=1, md=dict(sample_id="d9"))])], "pos": "back"}))
    assert len(posted) == 2 and shutters.mend(items) == []
    at = max(n for n, i in enumerate(items) if i["name"] == "exchange_holder")
    assert names(items[at - 1:at + 3]) == ["shclose", "exchange_holder", "shopen", "acquire_from_spec"]


def test_a_plan_that_is_moved_behind_the_end_of_the_night_still_closes_before_the_exchange():
    items = night()
    tail = items[-1]
    assert tail["name"] == "shclose"
    items += [dict(item_type="plan", name="exchange_holder", args=["b"], item_uid="late"), dict(item_type="plan", name="mv", args=["waxs", 0], item_uid="w")]
    fixes = shutters.mend(items)
    assert names([f["item"] for f in fixes]) == []  # the closing step at the end of the night stands right before it
    items.insert(-2, dict(item_type="plan", name="mv", args=["energy", 16000.0], item_uid="m"))
    assert names([f["item"] for f in shutters.mend(items)]) == ["shclose"]
