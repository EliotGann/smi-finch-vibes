import asyncio
from unittest.mock import AsyncMock

import pytest

from acquire.commissioning import Refused
from acquire.planner import Draft, Measurement, measure, preview
from acquire.service import Acquisition
from test_beamline_controls import IDLE, controls

PLACES = [dict(id=f"s{i}", holder_id="h", updated=1.5, name=f"Film {i}", project="films") for i in range(3)]
PLANS = ("load_sample", "acquire_from_spec", "shopen", "shclose")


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
    def __init__(self, **own):
        self.own = own

    def proposals(self, ids):
        return self.own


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
        acquire = service(Film=own)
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


def test_checking_adds_nothing_and_adding_sends_one_batch():
    draft = dict(samples=PLACES, exposure=1)
    ready = dict(IDLE, plan_queue_mode={"ignore_failures": False})
    acquire = service(ready)
    assert asyncio.run(acquire.post("measure", dict(draft=draft)))["runs"] == 3
    acquire.add_batch.assert_not_awaited()
    assert "Added 3 scans" in asyncio.run(acquire.post("measure", dict(draft=draft, submit=True)))["message"]
    assert len(acquire.add_batch.await_args.args[0]["items"]) == 6
    for blocked in (service(IDLE), service(ready, Film="pass-2"), service(ready, plans=("load_sample",))):
        with pytest.raises(Refused):
            asyncio.run(blocked.post("measure", dict(draft=draft, submit=True)))
        blocked.add_batch.assert_not_awaited()
