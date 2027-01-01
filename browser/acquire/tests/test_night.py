"""The plan of a night: the order of the bars, the exchanges they need, and what they cost."""

from acquire import night
from acquire.planner import Measurement, measure_bars

NAMES = {"a": "Bar A", "b": "Bar B", "c": "Bar C", "d": "Bar D"}
PLACES = dict(a=1, b=2, c=3, d=4)


def samples(*pairs):
    return [dict(id=f"{h}{i}", holder_id=h, updated=1.0, name=f"{h.upper()}{i}") for h, i in pairs]


def plan(chosen, mounted="a", **more):
    ask = Measurement(samples=chosen, exposure=1.0, q="saxs", **more)
    return measure_bars(ask, 1e4, mounted=mounted, bars=NAMES, exchange=True, places=PLACES, energy_now=16000.0)


def bars_in(result):
    return [NAMES[i["args"][0]] for i in result["items"] if i["name"] == "exchange_holder"]


def test_the_bar_on_the_stage_goes_first_and_each_bar_once_is_the_fewest_exchanges():
    result = plan(samples(("b", 1), ("c", 1), ("a", 1), ("b", 2), ("a", 2)))
    assert bars_in(result) == ["Bar B", "Bar C"] and result["night"]["exchanges"] == result["night"]["fewest"] == 2
    assert result["night"]["bars"] == ["Bar A", "Bar B", "Bar C"] and result["night"]["exchange_seconds"] == 360


def test_a_wished_order_is_kept_and_may_cost_an_exchange_more():
    chosen = samples(("a", 1), ("b", 1), ("c", 1))
    result = plan(chosen, bars_order=["c", "a", "b"])
    assert bars_in(result) == ["Bar C", "Bar A", "Bar B"] and (result["night"]["exchanges"], result["night"]["fewest"]) == (3, 2)


def test_important_samples_first_visit_a_bar_twice_and_the_cost_is_told():
    chosen = samples(("a", 1), ("a", 2), ("b", 1), ("b", 2), ("c", 1), ("c", 2))
    result = plan(chosen, important=["c2", "b1"])
    names = [i["args"][0] for i in result["items"] if i["name"] == "exchange_holder"]
    assert names == ["b", "c", "a", "b"] or names == ["b", "c", "a"]  # the bar it ends on goes on without an exchange
    assert result["night"]["fewest"] == 2 and result["night"]["exchanges"] > 2
    first = [i["args"][1] for i in result["items"] if i["name"] == "load_sample"][:2]
    assert sorted(first) == ["b1", "c2"]


def test_one_bar_on_the_stage_needs_no_exchange_and_says_so():
    result = plan(samples(("a", 1), ("a", 2)))
    assert result["night"]["exchanges"] == 0 and "exchange_holder" not in [i["name"] for i in result["items"]]
    assert result["night"]["align_seconds"] == 0 and result["seconds"] == 2


def test_the_queue_that_waits_decides_which_bar_is_on_the_stage_at_the_end():
    waiting = [dict(name="exchange_holder", args=["b"]), dict(name="load_sample", args=["b", "b1"]), dict(name="shclose")]
    assert night.last_bar(waiting) == "b" and night.last_bar([dict(name="shclose")]) is None
    result = plan(samples(("a", 1), ("b", 2)), mounted=night.last_bar(waiting))
    assert bars_in(result) == ["Bar A"] and result["items"][0]["name"] != "exchange_holder" and result["night"]["exchanges"] == 1
    assert [i["args"][0] for i in result["items"] if i["name"] == "load_sample"][0] == "b"


def test_the_first_sample_of_each_bar_can_be_looked_at_before_it_is_measured():
    result = plan(samples(("a", 1), ("a", 2), ("b", 1)), check_first=True)
    kinds = [i["name"] for i in result["items"] if i["name"] in ("exchange_holder", "load_sample", "queue_stop")]
    assert kinds[:3] == ["load_sample", "queue_stop", "load_sample"] and kinds.count("queue_stop") == 2
    stops = [n for n, i in enumerate(result["items"]) if i["name"] == "queue_stop"]
    assert [i["name"] for i in result["items"][stops[1] - 4:stops[1] - 1]] == ["shclose", "exchange_holder", "shopen"] and result["items"][stops[1] - 1]["args"][1] == "b1"
    assert sum("look on the camera" in s for s in result["steps"]) == 2


def test_the_bars_that_wait_in_the_queue_move_as_blocks_and_the_tidying_up_stays_at_the_end():
    from acquire.describe import describe
    from acquire.fates import blocks_of
    result = plan(samples(("a", 1), ("b", 1), ("b", 2), ("c", 1)), open_shutter=True, close_shutter=True)
    items = [dict(i, item_uid=f"u{n}") for n, i in enumerate(result["items"])]
    items.append(dict(item_type="plan", name="mv", args=["energy", 16000.0], item_uid="back"))
    blocks = blocks_of(items, [describe(i) for i in items])
    assert [(b["holder_id"], b["scans"]) for b in blocks] == [(None, 1), ("b", 2), ("c", 1)]
    tidy = {i["item_uid"] for i in items[-2:]}  # the last shclose and the way back of the energy
    assert items[-2]["name"] == "shclose" and {u for b in blocks for u in b["uids"]} == {i["item_uid"] for i in items} - tidy
    assert [i["name"] for i in items if i["item_uid"] in blocks[1]["uids"][:3]] == ["shclose", "exchange_holder", "shopen"] and blocks[0]["uids"][0] == "u0"  # an exchange with its shutter steps
    assert blocks_of(items[:3], [describe(i) for i in items[:3]]) == []


def test_the_fate_of_a_sample_is_the_last_that_ended_whatever_the_age():
    from acquire.fates import fates_of
    done = [dict(sample_id="a1", data=True, outcome="failed", finished=1, uid="x"), dict(sample_id="a1", data=True, outcome="completed", finished=2, uid="y", run_uids=["r"]),
            dict(sample_id=None, data=False, outcome="completed", finished=3, uid="z")]
    assert fates_of(done) == dict(a1=dict(outcome="completed", at=2, uid="y", run="r"))


def test_the_wait_at_the_first_film_is_a_wait_for_go_that_ends_by_itself_only_where_the_worker_can():
    chosen = samples(("a", 1), ("b", 1), ("c", 1))
    ask = Measurement(samples=chosen, exposure=1.0, q="saxs", check_first=True, check_timeout=600)
    base = dict(mounted="a", bars=NAMES, exchange=True, places=PLACES, energy_now=16000.0)
    waits = [i for i in measure_bars(ask, 1e4, waitable=True, waits="timeout_s", **base)["items"] if i["name"] == "wait_for_go"]
    assert len(waits) == 3 and all(i["kwargs"] == {"timeout_s": 600} for i in waits)
    result = measure_bars(ask, 1e4, waitable=True, waits="", **base)
    assert all("kwargs" not in i for i in result["items"] if i["name"] == "wait_for_go") and result["night"]["stops"] == 3 and result["night"]["by_itself"] == 0
    timed = measure_bars(ask, 1e4, waitable=True, waits="timeout_s", **base)
    assert timed["night"]["by_itself"] == 10 and any("by itself after 10 min" in s for s in timed["steps"])
    stopped = measure_bars(ask, 1e4, **base)
    assert [i["name"] for i in stopped["items"]].count("queue_stop") == 3 and "wait_for_go" not in [i["name"] for i in stopped["items"]]
