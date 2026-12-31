"""Many samples on many bars: spreading a list, a bar that sits the other way round, a sample that fell off, places in one go."""

import pytest
from smi_plans import SampleStore
from redis_json_dict import RedisJSONDict

from acquire import bars_many, spread
from acquire.samples import PREFIX, SampleBook
from acquire.tests.memory_redis import MemoryRedis

LIMITS = dict(stage_x=(-50., 50.), piezo_x=(-65000., 5000.))
BASE = dict(piezo_x=0., piezo_y=0., piezo_z=5000., stage_x=0., stage_y=1., stage_z=2.)


@pytest.fixture
def lab():
    client = MemoryRedis()
    book = SampleBook(client)
    book.edit(dict(op="holder", name="Old"), "pass-1")
    return type("Lab", (), dict(book=book, worker=SampleStore(RedisJSONDict(client, PREFIX))))


def add_list(lab, n, columns=None, start=0):
    for i in range(start, start + n):
        lab.book.edit(dict(op="add", name=f"Film_{i + 1:03d}", holder_id=None), "pass-1")
    found = lab.book.read(fresh=True)["samples"]
    for s in found:
        if columns:
            lab.book.edit(dict(op="edit", sample_id=s["id"], updated=s["updated"], name=s["name"], columns=columns(s)), "pass-1")
    return lab.book.read(fresh=True)["samples"]


def versions(samples):
    return [dict(sample_id=s["id"], updated=s["updated"]) for s in samples]


def spread_all(lab, samples, **more):
    return bars_many.edit(lab.book, dict(op="spread", samples=versions(samples), pitch=10, limits=LIMITS, dry_run=False, **more), "pass-1")


def bars_of(lab):
    cat = lab.book.read(fresh=True)
    names = {s["id"]: s["name"] for s in cat["samples"]}
    return {h["name"]: [names[i] for i in h["sample_ids"]] for h in cat["holders"] if h["name"] != "Old"}, cat


def test_how_many_fit_is_known_before_anything_is_done():
    assert spread.fits("stage_x", 10, LIMITS) == (11, "auto")
    assert spread.fits("stage_x", 10, LIMITS, first=0.5, direction="down")[0] == 6  # 0.5, -9.5 ... -49.5
    assert spread.fits("stage_x", 10, LIMITS, first=0.5)[1] == "down" and spread.fits("stage_x", 10, LIMITS, first=-20)[1] == "up"  # toward the longer way
    assert spread.fits("stage_x", 10, {}) == (None, "auto")
    with pytest.raises(ValueError, match="outside"):
        spread.fits("stage_x", 10, LIMITS, first=80)
    with pytest.raises(ValueError, match="distance"):
        spread.fits("stage_x", 0, LIMITS)


def test_a_hundred_samples_need_ten_bars_and_only_eight_places(lab):
    samples = add_list(lab, 100)
    plan = bars_many.edit(lab.book, dict(op="spread", samples=versions(samples), pitch=10, per_bar=10, limits=LIMITS, places=True), "pass-1")
    assert (plan["per_bar"], len(plan["bars"]), plan["places"]["fit"], plan["places"]["wait"]) == (10, 10, 8, ["Bar 9", "Bar 10"])
    assert [b["place"] for b in plan["bars"]] == [1, 2, 3, 4, 5, 6, 7, 8, None, None] and plan["positions"] == 0
    assert bars_of(lab)[0] == {}  # nothing was done by looking
    spread_all(lab, samples, per_bar=10, places=True)
    bars, cat = bars_of(lab)
    assert list(bars) == [f"Bar {i}" for i in range(1, 11)] and bars["Bar 1"][0] == "Film_001" and bars["Bar 10"][-1] == "Film_100"
    assert {h["name"]: h["place"] for h in cat["holders"]} == {"Old": None, **{f"Bar {i}": i for i in range(1, 9)}, "Bar 9": None, "Bar 10": None}
    assert all(s["holder_id"] for s in cat["samples"]) and cat["holders"][3]["layout"]["slots"] == 10


def test_full_bars_by_the_travel_when_the_number_is_not_given(lab):
    samples = add_list(lab, 25)
    plan = bars_many.edit(lab.book, dict(op="spread", samples=versions(samples), pitch=10, limits=LIMITS), "pass-1")
    assert (plan["capacity"], plan["per_bar"], [b["count"] for b in plan["bars"]]) == (11, 11, [11, 11, 3])
    with pytest.raises(ValueError, match="At most 10"):
        bars_many.edit(lab.book, dict(op="spread", samples=versions(samples), pitch=10, per_bar=11, reserve="first", limits=LIMITS), "pass-1")
    with pytest.raises(ValueError, match="Enter how many"):
        bars_many.edit(lab.book, dict(op="spread", samples=versions(samples), pitch=10), "pass-1")


def test_the_order_is_the_list_a_column_or_these_first(lab):
    samples = add_list(lab, 6, lambda s: dict(Priority=int(s["name"][-1]) % 3))
    ids = {s["name"]: s["id"] for s in samples}
    names = lambda **more: [r["name"] for b in bars_many.edit(lab.book, dict(op="spread", samples=versions(samples), pitch=10, per_bar=3, limits=LIMITS, **more), "pass-1")["bars"] for r in b["slots"]]
    assert names() == [f"Film_00{i}" for i in range(1, 7)]
    assert names(by="column", column="Priority") == ["Film_003", "Film_006", "Film_001", "Film_004", "Film_002", "Film_005"]
    assert names(by="column", column="Priority", descending=True)[:2] == ["Film_002", "Film_005"]
    assert names(first_ids=[ids["Film_005"], ids["Film_002"]])[:3] == ["Film_005", "Film_002", "Film_001"]
    assert names(by="name", descending=True)[0] == "Film_006"


def test_a_blank_keeps_a_slot_on_each_bar_and_slot_numbers_are_written(lab):
    samples = add_list(lab, 4)
    done = spread_all(lab, samples, per_bar=2, reserve="first", prefix="Rack", number=5)
    bars, cat = bars_of(lab)
    assert bars == {"Rack 5": ["Blank Rack 5", "Film_001", "Film_002"], "Rack 6": ["Blank Rack 6", "Film_003", "Film_004"]} and done["made"] == 2
    columns = {s["name"]: s["md"]["columns"]["Slot on bar"] for s in cat["samples"]}
    assert columns["Blank Rack 5"] == 1 and columns["Film_002"] == 3 and columns["Film_003"] == 2


def test_positions_are_worked_out_when_the_first_is_known_and_wait_to_be_confirmed(lab):
    samples = add_list(lab, 7)
    plan = bars_many.edit(lab.book, dict(op="spread", samples=versions(samples), pitch=10, first=45, direction="down", base=BASE, limits=LIMITS), "pass-1")
    assert (plan["capacity"], plan["positions"], plan["bars"][0]["slots"][1]["pose"]["stage_x"]) == (10, 7, 35)
    spread_all(lab, samples, first=45, direction="down", base=BASE)
    found = {s["name"]: s for s in lab.book.read(fresh=True)["samples"]}
    one, last = found["Film_001"], found["Film_007"]
    assert (one["nominal"]["stage_x"], one["nominal"]["stage_y"], last["nominal"]["stage_x"]) == (45, 1, -15) and one["md"]["to_confirm"]
    plain = bars_many.edit(lab.book, dict(op="spread", samples=versions([next(s for s in add_list(lab, 1, start=7) if not s["holder_id"])]), pitch=10, first=45, limits=LIMITS), "pass-1")
    assert plain["positions"] == 0 and "cannot be read" in plain["problems"][0]


def test_samples_on_a_bar_are_not_spread_again(lab):
    samples = add_list(lab, 3)
    spread_all(lab, samples, per_bar=3)
    with pytest.raises(ValueError, match="on Bar 1 already"):
        spread_all(lab, lab.book.read(fresh=True)["samples"], per_bar=3)


def test_a_bar_the_other_way_round_keeps_the_names_with_their_films(lab):
    samples = add_list(lab, 4)
    spread_all(lab, samples, per_bar=4, first=30, direction="down", base=BASE)
    cat = lab.book.read(fresh=True)
    hid = cat["holders"][-1]["id"]
    before = {s["name"]: s["nominal"]["stage_x"] for s in cat["samples"]}
    assert before == {"Film_001": 30, "Film_002": 20, "Film_003": 10, "Film_004": 0}
    lab.book.edit(dict(op="confirm", samples=versions(cat["samples"])), "pass-1")
    reply = bars_many.edit(lab.book, dict(op="reverse", holder_id=hid), "pass-1")
    cat = lab.book.read(fresh=True)
    after = {s["name"]: s for s in cat["samples"]}
    assert reply["moved"] == 4 and reply["reversed"] and {n: s["nominal"]["stage_x"] for n, s in after.items()} == {"Film_001": 0, "Film_002": 10, "Film_003": 20, "Film_004": 30}
    assert all(s["md"]["to_confirm"] for s in cat["samples"]) and [s["name"] for s in cat["samples"]] == [f"Film_00{i}" for i in range(1, 5)]
    assert cat["holders"][-1]["layout"]["reversed"] is True
    assert bars_many.edit(lab.book, dict(op="reverse", holder_id=hid), "pass-1")["reversed"] is False
    assert {s["name"]: s["nominal"]["stage_x"] for s in lab.book.read(fresh=True)["samples"]} == before


def test_a_gap_stays_a_gap_when_a_sample_fell_off(lab):
    samples = add_list(lab, 4)
    spread_all(lab, samples, per_bar=4, first=30, direction="down", base=BASE)
    cat = lab.book.read(fresh=True)
    second = next(s for s in cat["samples"] if s["name"] == "Film_002")
    bars_many.edit(lab.book, dict(op="gone", samples=versions([second])), "pass-1")
    cat = lab.book.read(fresh=True)
    found = {s["name"]: s for s in cat["samples"]}
    assert found["Film_002"]["md"]["gone"] and found["Film_003"]["md"]["columns"]["Slot on bar"] == 3 and found["Film_003"]["nominal"]["stage_x"] == 10
    assert lab.book.fallen( [s["id"] for s in cat["samples"]]) == ["Film_002"]
    bars_many.edit(lab.book, dict(op="gone", samples=versions([found["Film_002"]]), gone=False), "pass-1")
    assert not lab.book.read(fresh=True)["samples"][1]["md"].get("gone")


def test_places_in_one_go_and_what_they_push_out(lab):
    samples = add_list(lab, 3)
    spread_all(lab, samples, per_bar=1)
    cat = lab.book.read(fresh=True)
    one, two, three = (h["id"] for h in cat["holders"] if h["name"] != "Old")
    bars_many.edit(lab.book, dict(op="places", bars=[one, two], places=[2, 1]), "pass-1")
    assert {h["name"]: h["place"] for h in lab.book.read(fresh=True)["holders"]} == {"Old": None, "Bar 1": 2, "Bar 2": 1, "Bar 3": None}
    reply = bars_many.edit(lab.book, dict(op="places", bars=[three], places=[1]), "pass-1")
    assert reply["taken_out"] == ["Bar 2"]
    assert {h["name"]: h["place"] for h in lab.book.read(fresh=True)["holders"]} == {"Old": None, "Bar 1": 2, "Bar 2": None, "Bar 3": 1}
    with pytest.raises(ValueError, match="place of its own"):
        bars_many.edit(lab.book, dict(op="places", bars=[one, two], places=[3, 3]), "pass-1")


def test_names_do_not_repeat_existing_bars(lab):
    assert spread.bar_names(3, "Bar", ["bar 1", "Old", "Bar 3"]) == ["Bar 2", "Bar 4", "Bar 5"]


def test_the_very_first_bars_of_a_new_store_can_be_made():
    book = SampleBook(MemoryRedis())
    for n in "AB":
        book.edit(dict(op="add", name=n, holder_id=None), "pass-1")
    found = book.read(fresh=True)["samples"]
    bars_many.edit(book, dict(op="spread", samples=versions(found), pitch=10, per_bar=1, limits=LIMITS, places=True, dry_run=False), "pass-1")
    assert {h["name"]: h["place"] for h in book.read(fresh=True)["holders"]} == {"Bar 1": 1, "Bar 2": 2}


def test_whose_samples_these_are_is_kept_with_the_bar_and_the_samples(lab):
    from acquire.sample_sheet import parse
    table = parse(b"name,bar,owner\nF1,Rack,\nF2,Rack,Ortiz\nF3,Other,\n")
    roles = {**table["likely"], **table["roles"]}
    assert roles["owner"] == 2
    lab.book.edit(dict(op="import", headers=table["headers"], rows=table["rows"], roles=roles, owner="Lee", dry_run=False), "pass-1")
    found = {s["name"]: s["md"].get("owner") for s in lab.book.read(fresh=True)["samples"]}
    assert found == dict(F1="Lee", F2="Ortiz", F3="Lee")
    owners = {h["name"]: h["owner"] for h in lab.book.read(fresh=True)["holders"]}
    assert owners == {"Old": None, "Rack": None, "Other": "Lee"}  # Rack has two owners: it is nobody's
    hid = next(h["id"] for h in lab.book.read()["holders"] if h["name"] == "Rack")
    assert bars_many.edit(lab.book, dict(op="whose", holder_id=hid, owner="Ortiz"), "pass-1")["named"] == 2
    found = {s["name"]: s["md"].get("owner") for s in lab.book.read(fresh=True)["samples"]}
    assert found == dict(F1="Ortiz", F2="Ortiz", F3="Lee") and {h["name"]: h["owner"] for h in lab.book.read()["holders"]}["Rack"] == "Ortiz"
    bars_many.edit(lab.book, dict(op="whose", holder_id=hid, owner="", with_samples=False), "pass-1")
    assert {h["name"]: h["owner"] for h in lab.book.read()["holders"]}["Rack"] is None


def test_a_list_that_names_a_sample_again_does_not_take_it_from_its_owner(lab):
    lab.book.edit(dict(op="import", headers=["name"], rows=[["F1"]], roles=dict(name=0), owner="Lee", dry_run=False), "pass-1")
    check = lab.book.edit(dict(op="import", headers=["name"], rows=[["F1"]], roles=dict(name=0), owner="Ortiz"), "pass-1")
    assert check["foreign"] == 1 and check["need_names"] and check["matched_rows"][0]["owner"] == "Lee"
    lab.book.edit(dict(op="import", headers=["name"], rows=[["F1"]], roles=dict(name=0), owner="Ortiz", names="update", dry_run=False), "pass-1")
    assert lab.book.read(fresh=True)["samples"][0]["md"]["owner"] == "Lee"
    lab.book.edit(dict(op="import", headers=["name"], rows=[["F1"]], roles=dict(name=0), owner="Ortiz", names="new", dry_run=False), "pass-1")
    assert {s["name"]: s["md"]["owner"] for s in lab.book.read(fresh=True)["samples"]} == {"F1": "Lee", "F1 (2)": "Ortiz"}


def test_the_owner_travels_into_the_run_and_the_queue_rows():
    from acquire.describe import describe
    from acquire.planner import Measurement, measure_bars
    ask = Measurement(samples=[dict(id="a1", holder_id="a", updated=1.0, name="A1", owner="Ortiz")], exposure=1.0, q="saxs")
    item = measure_bars(ask, 1e4, mounted="a", bars={"a": "Bar A"}, energy_now=16000.0)["items"][-3:]
    spec = next(i for i in item if i["name"] == "acquire_from_spec")["args"][0]
    assert spec["md"]["owner"] == "Ortiz" and spec["md"]["sample_id"] == "a1" and "owner" not in spec["name"]
    assert describe(next(i for i in item if i["name"] == "acquire_from_spec"))["owner"] == "Ortiz"


def test_a_position_is_seen_or_taken_over_and_the_plan_counts_what_nobody_looked_at(lab):
    samples = add_list(lab, 4)
    spread_all(lab, samples, per_bar=4, first=30, direction="down", base=BASE)
    found = lab.book.read(fresh=True)["samples"]
    lab.book.edit(dict(op="confirm", samples=versions(found[:1])), "pass-1")
    lab.book.edit(dict(op="confirm", how="taken", samples=versions(lab.book.read(fresh=True)["samples"][1:3])), "pass-1")
    state = {s["name"]: ("to_confirm" in s["md"], s["md"].get("checked")) for s in lab.book.read(fresh=True)["samples"]}
    assert state == {"Film_001": (False, "seen"), "Film_002": (False, "taken"), "Film_003": (False, "taken"), "Film_004": (True, None)}
    ids = [s["id"] for s in lab.book.read()["samples"]]
    assert [m for _, _, m in lab.book.saved_with(ids)] == ["", "taken", "taken", "worked"]
    assert lab.book.read()["samples"][0]["md"]["checked"] == "seen"
