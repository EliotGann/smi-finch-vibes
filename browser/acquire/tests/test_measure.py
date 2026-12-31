import asyncio
from unittest.mock import AsyncMock

import pytest

from acquire.commissioning import Refused
from acquire.samples import SampleBook
from acquire.tests.memory_redis import MemoryRedis
from acquire.planner import Draft, Measurement, Quick, measure, preview, quick
from acquire.service import Acquisition
from test_beamline_controls import IDLE, controls

PLACES = [dict(id=f"s{i}", holder_id="h", updated=1.5, name=f"Film {i}", project="films") for i in range(3)]
PLANS = ("load_sample", "acquire_from_spec", "shopen", "shclose", "count", "scan", "rel_scan", "grid_scan", "rel_grid_scan", "mv", "move_stages", "det_exposure_time")


def spec(item):
    return item["args"][0]


def test_single_exposures_visit_each_sample_and_link_its_run():
    plan = measure(Measurement(samples=PLACES, exposure=2, q="saxs", open_shutter=True, close_shutter=True), 1e6)
    assert [i["name"] for i in plan["items"]] == ["shopen", *["load_sample", "acquire_from_spec"] * 3, "shclose"]
    assert plan["items"][1]["args"] == ["h", "s0", 1.5, 1e6]
    first = spec(plan["items"][2])
    assert (first["name"], first["project_name"], first["exposure_s"], first["axes"]) == ("Film 0", "films", 2, [])
    assert first["md"] == dict(sample_id="s0", holder_id="h") and first["detectors"] == ["pil2M"]
    assert (plan["runs"], plan["images"], plan["seconds"]) == (3, 3, 6)


def test_spreadsheet_columns_reach_the_scan():
    place = dict(PLACES[0], metadata={"Thickness (nm)": 20, "notes": "annealed"})
    md = spec(measure(Measurement(samples=[place], exposure=1), 1e6)["items"][1])["md"]
    assert md == dict(sample_id="s0", holder_id="h", sample_metadata=place["metadata"])


def test_arc_series_moves_the_beamstop_too_and_alternates_direction():
    plan = measure(Measurement(samples=PLACES, exposure=1, arc=[0, 20]), 1e6)
    axes = [spec(i)["axes"][0] for i in plan["items"] if i["name"] == "acquire_from_spec"]
    assert [a["values"] for a in axes] == [[0, 20], [20, 0], [0, 20]]
    assert {a["device"] for a in axes} == {"waxs"} and plan["images"] == 6


def test_custom_scans_never_move_the_arc_without_its_beamstop():
    for device in ("waxs.arc", "waxs"):
        axis = dict(type="motor", params=dict(name="arc", device=device, values=[0, 20], speed=2))
        assert spec(preview(Draft(name="x", exposure=1, axes=[axis]))["item"])["axes"][0]["device"] == "waxs"
        axis["params"]["values"] = [12]
        with pytest.raises(ValueError):
            preview(Draft(name="x", exposure=1, axes=[axis]))


def test_the_present_position_is_not_moved():
    plan = measure(Measurement(samples=[], here=" test ", exposure=1), None)
    assert [i["name"] for i in plan["items"]] == ["acquire_from_spec"] and spec(plan["items"][0])["name"] == "test"
    assert "does not open" in plan["warnings"][0]


@pytest.mark.parametrize("change", [
    dict(samples=[]), dict(here="also"), dict(arc=[0, 12]), dict(arc=[5], q="saxs"), dict(exposure=0),
    dict(arc=[float("nan")]), dict(samples=[dict(PLACES[0], id="a b")])])
def test_unusable_measurements_are_refused(change):
    with pytest.raises(ValueError):
        measure(Measurement(**{**dict(samples=PLACES, exposure=1), **change}), 1e6)


class Book:
    def bars(self):
        return dict(mounted="h", names=dict(h="Bar"))

    def __init__(self, **own):
        self.own, self.stages, self.guessed, self.gone = own, {}, set(), set()

    def fallen(self, ids):
        return [f"Film {i}" for i in self.gone if i in ids]

    def saved_with(self, ids):
        return [(f"Film {i}", dict(self.stages.get(i, {})), i in self.guessed) for i in ids]

    def proposals(self, ids):
        return {i: (f"Film {i}", p) for i, p in self.own.items() if i in ids}


class Access:
    def __init__(self, **closed):
        self.closed = closed

    async def check(self, sessions, fresh=False):
        return {s: dict(ok=s not in self.closed, exists=self.closed.get(s), reason="is not open to someone", title="") for s in sessions}


def service(status=IDLE, plans=PLANS, **own):
    ctl, _ = controls(status, plans=plans)
    backend = type("Backend", (), dict(controls=ctl, read=AsyncMock(return_value=status)))()
    found = Acquisition(backend, dict(bookmarks=True, bookmark_goto_max_um=1e6))
    found.bookmarks = Book(**own)
    found.proposal = AsyncMock(return_value="pass-1")
    found.add_batch = AsyncMock(return_value={"success": True})
    return found


def test_going_to_a_sample_switches_to_its_proposal_first(monkeypatch):
    for own, active, swaps in (("pass-2", "pass-1", 1), ("pass-1", "pass-1", 0)):
        acquire = service(s=own)
        acquire.access = Access()
        acquire.controls = type("Controls", (), dict(proposal=AsyncMock()))()
        acquire.beamline_state = AsyncMock(return_value=dict(proposal=active))
        move = acquire.backend.controls.submit_named = AsyncMock(return_value={})
        body = dict(op="goto", holder_id="h", sample_id="s", updated=1.0)
        asyncio.run(acquire.post("bookmark", body))
        assert acquire.controls.proposal.await_count == swaps and move.await_args.args[0] == "load_sample"
    acquire.beamline_state.return_value = dict(proposal="pass-3")
    acquire.controls.proposal.side_effect = Refused("no access")
    move.reset_mock()
    with pytest.raises(Refused, match="no access"):
        asyncio.run(acquire.post("bookmark", body))
    move.assert_not_awaited()


def switching(ready=dict(IDLE, plan_queue_mode={"ignore_failures": False}), **own):
    """A worker whose load_sample can also switch the proposal."""
    acquire = service(ready, **own)
    read = acquire.backend.controls.get

    async def get(path):
        reply = await read(path)
        if path == "plans/allowed":
            reply["plans_allowed"]["load_sample"] = {"parameters": [{"name": "holder_id"}, {"name": "proposal"}]}
        return reply
    acquire.backend.controls.get = get
    acquire.access = Access()
    return acquire


def test_a_batch_switches_between_proposals_that_were_checked_first():
    acquire = switching(s0="pass-1", s1="pass-2", s2="pass-1")
    body = dict(draft=dict(samples=PLACES, exposure=1), submit=True)
    plan = asyncio.run(acquire.post("measure", dict(body, submit=False)))
    assert [s for s in plan["steps"] if "Switch" in s] == ["Switch new data to pass-2", "Switch new data to pass-1"]
    assert not any("Afterwards" in w for w in plan["warnings"])
    asyncio.run(acquire.post("measure", body))
    items = acquire.add_batch.await_args.args[0]["items"]
    assert [i["args"][4] for i in items if i["name"] == "load_sample"] == ["pass-1", "pass-2", "pass-1"]
    acquire.bookmarks.own["s2"] = "pass-2"
    assert any("keeps going to pass-2" in w for w in asyncio.run(acquire.post("measure", dict(body, submit=False)))["warnings"])
    acquire.add_batch.reset_mock()
    acquire.access = Access(**{"pass-2": True})
    with pytest.raises(Refused, match="pass-2 is not open to someone"):
        asyncio.run(acquire.post("measure", body))
    acquire.access, acquire.bookmarks.own["s2"] = Access(), None
    with pytest.raises(Refused, match="has no proposal"):
        asyncio.run(acquire.post("measure", body))
    acquire.add_batch.assert_not_awaited()


AT = [dict(p, at=[100.0 * i, 50.0]) for i, p in enumerate(PLACES)]


def test_quick_scans_around_samples_name_the_proposal_too():
    acquire = switching(s0="pass-2", s1="pass-1")
    asyncio.run(acquire.post("quick-scan", dict(scan=dict(kind="line_x", where="samples", samples=AT[:2], width=20, nx=3))))
    items = acquire.add_batch.await_args.args[0]["items"]
    assert [i["name"] for i in items] == ["load_sample", "scan"] * 2 and [i["args"][4] for i in items[::2]] == ["pass-2", "pass-1"]
    assert items[3]["args"] == [["pil2M"], "sample_piezo_x", 90, 110, "sample_piezo_y", 50, 50]
    assert items[3]["kwargs"]["md"]["sample_id"] == "s1" and items[3]["kwargs"]["num"] == 3


def test_quick_scans_return_to_where_they_began():
    here = quick(Quick(kind="grid", name="a", width=40, height=20, nx=5, ny=3), None)
    assert here == [dict(item_type="plan", name="rel_grid_scan", kwargs=dict(md=dict(sample_name="a")),
                         args=[["pil2M"], "sample_piezo_y", -10, 10, 3, "sample_piezo_x", -20, 20, 5])]
    spot = dict(where="spot", spot=[7, 9], name="b")
    line = quick(Quick(kind="line_y", nx=4, width=10, **spot), None, home=[1, 2])
    assert line[0]["args"][1:] == ["sample_piezo_y", 4, 14, "sample_piezo_x", 7, 7] and line[1]["args"] == [dict(piezo_x=1, piezo_y=2)]
    assert [i["name"] for i in quick(Quick(kind="image", **spot), None, home=[1, 2])] == ["move_stages", "count", "move_stages"]
    assert quick(Quick(kind="image", name="Film 0", tag=PLACES[0]), None)[0]["kwargs"]["md"]["sample_id"] == "s0"
    for bad in (dict(kind="image"), dict(kind="image", where="spot", name="x"), dict(kind="image", where="samples"), dict(kind="grid", name="x", nx=100, ny=100)):
        with pytest.raises(ValueError):
            quick(Quick(**bad), None)


def test_a_quick_scan_runs_at_once_only_alone_and_idle():
    acquire = switching(s="pass-1")
    sent = acquire.backend.controls.submit_named = AsyncMock(return_value=dict(state="accepted"))
    asyncio.run(acquire.post("quick-scan", dict(now=True, scan=dict(kind="line_x", name="a"))))
    assert sent.await_args.args[0] == "rel_scan" and sent.await_args.kwargs["kwargs"]["md"] == dict(sample_name="a")
    for scan in (dict(kind="image", where="samples", samples=AT[:1]), dict(kind="image", where="spot", spot=[1, 2], name="a")):
        with pytest.raises(Refused):
            asyncio.run(acquire.post("quick-scan", dict(now=True, scan=scan)))
    busy = switching(ready=dict(IDLE, re_state="running", manager_state="executing_queue"), s="pass-1")
    with pytest.raises(Refused):
        asyncio.run(busy.post("quick-scan", dict(now=True, scan=dict(kind="image", name="a"))))


def test_a_typed_detector_exposure_is_set_first_once_in_the_queue():
    acquire = switching(s0="pass-1", s1="pass-1")
    asyncio.run(acquire.post("quick-scan", dict(scan=dict(kind="image", where="samples", samples=AT[:2], exposure=0.5))))
    items = acquire.add_batch.await_args.args[0]["items"]
    assert [i["name"] for i in items] == ["det_exposure_time", "load_sample", "count", "load_sample", "count"] and items[0]["args"] == [0.5, 0.5]
    asyncio.run(acquire.post("quick-scan", dict(scan=dict(kind="line_x", name="a"))))
    assert [i["name"] for i in acquire.add_batch.await_args.args[0]["items"]] == ["rel_scan"]
    for bad in (0, -1, 7200):
        with pytest.raises(ValueError):
            Quick(kind="image", name="a", exposure=bad)


def test_an_immediate_scan_sets_the_exposure_and_waits_for_it():
    acquire = switching(s="pass-1")
    ctrl = acquire.backend.controls
    sent = ctrl.submit_named = AsyncMock(return_value=dict(state="accepted"))
    asyncio.run(acquire.post("quick-scan", dict(now=True, scan=dict(kind="line_x", name="a", exposure=2))))
    assert [c.args[0] for c in sent.await_args_list] == ["det_exposure_time", "rel_scan"] and sent.await_args_list[0].args[1] == [2, 2]
    ctrl.command = dict(state="finished", outcome="failed", message="no detector")
    sent.reset_mock()
    with pytest.raises(Refused, match="no detector"):
        asyncio.run(acquire.post("quick-scan", dict(now=True, scan=dict(kind="line_x", name="a", exposure=2))))
    assert sent.await_count == 1


def test_going_to_a_sample_lets_a_newer_worker_switch():
    acquire = switching(s="pass-2")
    acquire.controls = type("Controls", (), dict(proposal=AsyncMock()))()
    acquire.beamline_state = AsyncMock(return_value=dict(proposal="pass-1"))
    move = acquire.backend.controls.submit_named = AsyncMock(return_value={})
    body = dict(op="goto", holder_id="h", sample_id="s", updated=1.0)
    asyncio.run(acquire.post("bookmark", body))
    assert move.await_args.args[1] == ["h", "s", 1.0, 1e6, "pass-2"] and not acquire.controls.proposal.await_count
    acquire.access = Access(**{"pass-2": True})
    with pytest.raises(Refused):
        asyncio.run(acquire.post("bookmark", body))
    assert move.await_count == 1


def test_a_list_is_checked_with_the_facility_before_it_is_imported():
    acquire = service()
    acquire.bookmarks = SampleBook(MemoryRedis())
    acquire.access = Access(**{"pass-3": False, "pass-4": True})
    body = dict(op="import", headers=["n", "p"], rows=[["A", 1], ["B", 3], ["C", 4]], roles=dict(name=0, proposal=1))
    reply = asyncio.run(acquire.post("bookmark", body))
    assert set(reply["access"]) == {"pass-3", "pass-4"} and reply["new"] == 3
    with pytest.raises(Refused, match="pass-3 does not exist"):
        asyncio.run(acquire.post("bookmark", dict(body, dry_run=False)))
    reply = asyncio.run(acquire.post("bookmark", dict(body, dry_run=False, skip=["pass-3"])))
    assert [s["name"] for s in reply["catalogue"]["samples"]] == ["A", "C"]


def test_checking_adds_nothing_and_adding_sends_one_batch():
    draft = dict(samples=PLACES, exposure=1)
    ready = dict(IDLE, plan_queue_mode={"ignore_failures": False})
    acquire = service(ready)
    assert asyncio.run(acquire.post("measure", dict(draft=draft)))["runs"] == 3
    acquire.add_batch.assert_not_awaited()
    assert "Added 3 scans" in asyncio.run(acquire.post("measure", dict(draft=draft, submit=True)))["message"]
    assert len(acquire.add_batch.await_args.args[0]["items"]) == 6
    for blocked in (service(IDLE), service(ready, s1="pass-2"), service(ready, plans=("load_sample",))):
        with pytest.raises(Refused):
            asyncio.run(blocked.post("measure", dict(draft=draft, submit=True)))
        blocked.add_batch.assert_not_awaited()


def test_temperatures_visit_every_sample_before_the_next_temperature():
    plan = measure(Measurement(samples=PLACES, exposure=1, temperatures=[30, 60], soak=120), 1e6)
    scans = [spec(i) for i in plan["items"] if i["name"] == "acquire_from_spec"]
    assert [s["name"] for s in scans] == ["Film 0", "Film 1", "Film 2", "Film 2", "Film 1", "Film 0"]
    first = scans[0]["axes"][0]
    assert first == dict(type="temperature", values=[30], soak=120, heater="linkam")
    assert [bool(s["axes"]) and s["axes"][0]["values"] for s in scans] == [[30]] * 3 + [[60]] * 3
    assert [s["axes"][0]["soak"] for s in scans] == [120, 0, 0] * 2  # each scan holds its temperature, only the first waits
    assert (plan["runs"], plan["images"], plan["seconds"]) == (6, 6, 6 + 240)
    assert plan["steps"][0].startswith("Heat to 30 °C and wait 120 s") and any("stays at 60" in w for w in plan["notes"])
    here = measure(Measurement(samples=[], here="x", exposure=1, temperatures=[30, 60]), None)
    assert [bool(spec(i)["axes"]) for i in here["items"]] == [True, True]
    for bad in (dict(temperatures=[30, 30]), dict(temperatures=[5000]), dict(temperatures=[float("nan")])):
        with pytest.raises(ValueError):
            measure(Measurement(samples=PLACES, exposure=1, **bad), 1e6)


def test_temperatures_need_a_connected_heater():
    acquire = switching(s0="pass-1")
    acquire.store = object()
    body = dict(draft=dict(samples=PLACES[:1], exposure=1, temperatures=[30]), submit=False)
    acquire.beamline_state = AsyncMock(return_value=dict(linkam=dict(temperature=None)))
    with pytest.raises(Refused, match="Linkam"):
        asyncio.run(acquire.post("measure", body))
    acquire.beamline_state = AsyncMock(return_value=dict(linkam=dict(temperature=24.6)))
    assert asyncio.run(acquire.post("measure", body))["runs"] == 1


def ask(acquire, samples, **more):
    return asyncio.run(acquire.post("measure", dict(draft=dict(samples=samples, exposure=1), **more)))


def test_a_position_is_both_stages():
    acquire = switching(s0="pass-1", s1="pass-1")
    acquire.bookmarks.stages = dict(s0=dict(stage_x=10.0), s1=dict(stage_x=12.0))
    assert ask(acquire, PLACES[:2])["ask"] == []  # the worker goes back to both
    acquire.bookmarks.stages["s1"] = {}
    assert "Film s1 has no saved position of the coarse stage" in ask(acquire, PLACES[:2])["ask"][0]
    acquire.bookmarks.guessed = {"s1"}
    assert any("1 of 2 positions were never looked at (1 worked out, 0 taken over from others)" in a and "that film is missed" in a for a in asyncio.run(acquire.doubts(["s0", "s1"])))
    body = dict(scan=dict(kind="image", where="samples", samples=AT[:2]))
    assert len(asyncio.run(acquire.post("quick-scan", body))["ask"]) == 2
    acquire.add_batch.assert_not_awaited()
    asyncio.run(acquire.post("quick-scan", dict(body, confirmed=True)))
    acquire.add_batch.assert_awaited_once()


def test_an_older_worker_that_moves_only_the_piezo_is_not_given_such_a_batch():
    acquire = service(dict(IDLE, plan_queue_mode={"ignore_failures": False}), plans=[p for p in PLANS if p != "move_stages"], s0="pass-1", s1="pass-1")
    acquire.bookmarks.stages = dict(s0=dict(stage_x=10.0), s1=dict(stage_x=12.0))
    with pytest.raises(Refused, match="moves only the fine stage"):
        ask(acquire, PLACES[:2])
    acquire.bookmarks.stages["s1"] = dict(stage_x=10.01)
    acquire.current_pose = AsyncMock(return_value=dict(stage_x=15.0))
    assert "has moved" in ask(acquire, PLACES[:2])["ask"][0]


def test_scans_added_later_go_before_the_closing_of_the_shutter():
    acquire = switching(s0="pass-1")
    waiting = [dict(name="acquire_from_spec", item_uid="a", args=[{}]), dict(name="mv", item_uid="b", args=["energy", 7000.0]), dict(name="shclose", item_uid="c")]
    acquire.backend.get = AsyncMock(return_value=dict(items=waiting))
    items = [dict(name="count")]
    asyncio.run(acquire.enqueue(items))
    assert acquire.add_batch.await_args.args[0] == dict(items=items, before_uid="c")
    asyncio.run(acquire.enqueue([dict(name="shopen"), *items]))
    assert acquire.add_batch.await_args.args[0]["pos"] == "back"
    assert asyncio.run(acquire.leftover_energy(12000.0)) == 7000 and asyncio.run(acquire.leftover_energy(7000.0)) is None


def test_the_area_of_new_spots_is_bounded():
    for area in ((1e6, 0), (float("inf"), 1), (-1, 5)):
        with pytest.raises(ValueError):
            Measurement(samples=PLACES, exposure=1, spots=area)


def test_a_measurement_is_repeated_where_its_sample_is_now():
    acquire = switching(s0="pass-1")
    spec = dict(name="Film 0", md=dict(sample_id="s0"), axes=[dict(type="spatial", x=[10, 20], center=[15, 0])], spots=dict(x=[0, 1], y=[0, 0], center=[0, 0]))
    acquire.backend.get = AsyncMock(return_value=dict(items=[dict(item_uid="old", item_type="plan", name="acquire_from_spec", args=[spec], result={}), dict(item_uid="c", name="count", args=[["pil2M"]])]))
    acquire.bookmarks.whereabouts = lambda i: dict(holder_id="h", updated=9.0, at=[50.0, 60.0])
    asyncio.run(acquire.post("queue-repeat", dict(uid="old")))
    go, scan = acquire.add_batch.await_args.args[0]["items"]
    assert go["args"][:3] == ["h", "s0", 9.0] and scan["args"][0]["spots"]["center"] == [50.0, 60.0] and scan["args"][0]["axes"][0]["x"] == [45.0, 55.0] and "result" not in scan
    acquire.bookmarks.whereabouts = lambda i: None
    for uid in ("old", "c", "gone"):
        with pytest.raises(Refused):
            asyncio.run(acquire.post("queue-repeat", dict(uid=uid)))


def test_an_alignment_counts_until_the_sample_is_placed_again():
    import json
    import time
    from acquire.samples import PREFIX
    client = MemoryRedis()
    book = SampleBook(client)
    client.set(PREFIX + "schema_version", "1")
    pose = dict(piezo_x=1.0, piezo_y=2.0, piezo_z=3.0)
    book.edit(dict(op="add", name="film", new_holder="bar", pose=pose, mount=True), "pass-1")
    s = book.catalogue["samples"][0]
    place = {k: v for k, v in (s["refined"] or s["nominal"]).items() if isinstance(v, (int, float))}
    client.set(PREFIX + "aligned:" + s["id"], json.dumps(dict(place=place, ok=True, at=1.0, axes=dict(piezo_th=0.2), angle=0.1)))
    assert book.aligned() == {s["id"]} and book.catalogue["samples"][0]["aligned"]["axes"] == dict(piezo_th=0.2)
    s = book.catalogue["samples"][0]
    book.edit(dict(op="edit", sample_id=s["id"], updated=s["updated"], name="film b"), "pass-1")
    assert book.aligned() == {s["id"]}
    hid = book.catalogue["mounted"]
    book.edit(dict(op="holder", name="other"), "pass-1")
    other = next(h["id"] for h in book.catalogue["holders"] if h["id"] != hid)
    book.edit(dict(op="mount", holder_id=other, previous=hid), "pass-1")
    book.edit(dict(op="mount", holder_id=hid, previous=other), "pass-1")
    assert book.aligned() == {s["id"]}  # the mount is kinematic
    for ask in (dict(holder_id=hid), dict(samples=[s["id"]])):
        book.edit(dict(op="realign", **ask), "pass-1")
        assert book.aligned() == set() and "aligned" not in (book.catalogue["samples"][0].get("aligned") or {})
        client.set(PREFIX + "aligned:" + s["id"], json.dumps(dict(place=place, ok=True, at=time.time(), axes={}, angle=0.1)))
        assert book.aligned() == {s["id"]}
    with pytest.raises(ValueError):
        book.edit(dict(op="realign"), "pass-1")
    s = book.catalogue["samples"][0]
    book.edit(dict(op="place", sample_id=s["id"], updated=s["updated"], pose=dict(pose, piezo_x=9.0)), "pass-1")
    assert book.aligned() == set()


def test_a_film_that_was_left_out_is_aligned_again_when_repeated():
    from acquire.workstation import summarize
    from acquire.planner import used_places

    spec = dict(name="Film 0", if_aligned=True, md=dict(sample_id="s0"), axes=[dict(type="incidence", values=[0.1])], spots=dict(x=[0], center=[1, 2]))
    old = dict(item_uid="old", item_type="plan", name="acquire_from_spec", args=[spec], result=dict(exit_status="completed", run_uids=[]))
    assert summarize(old)["outcome"] == "skipped" and used_places([old]) == {}
    assert summarize(dict(old, result=dict(exit_status="completed", run_uids=["u"])))["outcome"] == "completed"
    acquire = switching(s0="pass-1")
    acquire.backend.get = AsyncMock(return_value=dict(items=[old]))
    here = dict(holder_id="h", updated=9.0, at=[50.0, 60.0])
    acquire.bookmarks.whereabouts = lambda i: dict(here, aligned=dict(ok=False, routine="quickalign_gisaxs", angle=0.2))
    asyncio.run(acquire.post("queue-repeat", dict(uid="old")))
    go = acquire.add_batch.await_args.args[0]["items"][0]
    assert go["name"] == "align_sample" and go["args"][:3] == ["h", "s0", 9.0] and go["args"][4:] == ["quickalign_gisaxs", 0.2, "pass-1", True, True]
    acquire.bookmarks.whereabouts = lambda i: dict(here, aligned=dict(ok=True))
    asyncio.run(acquire.post("queue-repeat", dict(uid="old")))
    assert acquire.add_batch.await_args.args[0]["items"][0]["name"] == "load_sample"


def films(n=3, **more):
    from acquire.planner import Alignment, Measurement
    places = [dict(id=f"s{i}", holder_id="h", updated=1.0 + i, name=f"Film {i}", at=[1000.0 * i, 50.0]) for i in range(n)]
    return Measurement(samples=places, exposure=1, incidence=[0.1, 0.2], **{"align": Alignment(), **more})


def names_of(plan):
    return [i["name"] for i in plan["items"]]


def test_films_are_aligned_one_after_the_other_and_then_measured():
    from acquire.planner import Alignment, follow, measure
    plan = measure(films(), 6e4, {"s1": "pass-2"}, "pass-1", batch=True)
    assert names_of(plan) == ["align_samples", *["load_sample", "acquire_from_spec"] * 3]
    assert plan["items"][0]["args"] == ["h", [["s0", 1.0, ""], ["s1", 2.0, "pass-2"], ["s2", 3.0, ""]], 6e4, "alignment_gisaxs", 0.15, True, True]
    assert plan["seconds"] == 3 * 90 + 6 and any("Align 3 samples" in s for s in plan["steps"])
    for alone in (measure(films(), 6e4), measure(films(align=Alignment(together=False)), 6e4, batch=True), measure(films(1), 6e4, batch=True)):
        assert "align_samples" not in names_of(alone) and names_of(alone)[0] == "align_sample"
    some = measure(films(align=Alignment(when="missing")), 6e4, aligned={"s0"}, batch=True)["items"][0]
    assert [f[0] for f in some["args"][1]] == ["s1", "s2"]
    # heated first, and again at every temperature if asked; nothing waits twice
    for when, times in (("temperature", 2), ("once", 1)):
        hot = measure(films(align=Alignment(when=when), temperatures=[30, 60], soak=120, heater="lakeshore", heater_off=True), 6e4, batch=True)
        batches = [i["args"][7:] for i in hot["items"] if i["name"] == "align_samples"]
        assert batches == [[30, 120, "lakeshore"], [60, 120, "lakeshore"]][:times] and names_of(hot)[-1] == "lakeshore_off"
        warm = [i["args"][0]["axes"][0] for i in hot["items"] if i["name"] == "acquire_from_spec"]
        assert {a["heater"] for a in warm} == {"lakeshore"} and [a["soak"] for a in warm] == [0, 0, 0, 0 if times == 2 else 120, 0, 0]
    fresh, first, _ = follow(plan["items"], {"s1": ("h", 9.0, (0, 0))})
    assert first == 0 and fresh[0]["args"][1][1] == ["s1", 9.0, "pass-2"]


def test_an_exposure_for_each_angle_follows_its_angle():
    from acquire.describe import describe
    from acquire.planner import measure
    plan = measure(films(2, align=None, arc=[0, 20], exposures=[0.5, 5]), 6e4)
    arcs = [i["args"][0]["axes"][0] for i in plan["items"] if i["name"] == "acquire_from_spec"]
    assert [(a["values"], a["exposures"]) for a in arcs] == [([0, 20], [0.5, 5]), ([20, 0], [5, 0.5])]
    assert plan["seconds"] == 2 * 2 * 5.5
    assert describe(next(i for i in plan["items"] if i["name"] == "acquire_from_spec"))["seconds"] == 11
    late = measure(films(2, align=None, arc=[0, 20], exposures=[0.5, 5], arc_last=True), 6e4)
    assert [i["args"][0]["exposure_s"] for i in late["items"] if i["name"] == "acquire_from_spec"] == [0.5, 0.5, 5, 5]
    with pytest.raises(ValueError, match="one exposure"):
        measure(films(2, exposures=[1], exposures_of="incidence"), 6e4)


def test_waiting_for_go_comes_right_before_the_scan():
    from acquire.describe import describe
    from acquire.planner import measure
    assert names_of(measure(films(2, align=None, wait="each", wait_for="Start the pump"), 6e4)) == ["load_sample", "wait_for_go", "acquire_from_spec"] * 2
    plan = measure(films(2, align=None, wait="start", wait_for="Start the pump"), 6e4)
    assert names_of(plan).count("wait_for_go") == 1
    assert describe(plan["items"][1])["waits"] and describe(plan["items"][1])["what"] == "Wait for Go: Start the pump"


def test_file_names_of_ones_own():
    from acquire.planner import example_name, measure
    parts = [dict(part="text", label="run2"), dict(part="incidence", digits=1), dict(part="energy", digits=0)]
    spec = next(i for i in measure(films(1, align=None, name_parts=parts), 6e4)["items"] if i["name"] == "acquire_from_spec")["args"][0]
    assert spec["name_tokens"] == ["run2", dict(part="incidence", digits=1), dict(part="energy", digits=0)]
    assert example_name(spec, 16100.4) == "Film 0_run2_ai0.1_16100eV"
    assert example_name(dict(spec, name_tokens=[]), 16100) == "Film 0_n00001"
    with pytest.raises(ValueError, match="cannot show the phi"):
        measure(films(1, align=None, name_parts=[dict(part="phi")]), 6e4)
