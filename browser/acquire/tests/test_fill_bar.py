"""Filling a bar from two placed samples: the arithmetic, the limits, and the mark that stays until someone looked."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from acquire.commissioning import Refused
from acquire.fill_bar import propose
from test_measure import switching
from test_samples import POSE, client, lab  # noqa: F401 - the fixtures


def sample(i, x=None, y=0., slot=None, **more):
    pose = dict(frame="lab", piezo_x=x, piezo_y=y, piezo_z=10., **more) if x is not None else None
    return dict(id=f"s{i}", name=f"Film {i}", nominal=pose, md={"columns": {"Slot on bar": slot}} if slot is not None else {})


def test_the_rest_continues_at_the_spacing_of_the_last_two():
    bar = [sample(0, 0.), sample(1, 2500., 100.), *map(sample, range(2, 6))]
    plan = propose(bar)
    assert plan["step"]["piezo_x"] == 2500 and plan["step"]["piezo_y"] == 100 and "piezo_z" not in plan["step"]
    assert [r["pose"]["piezo_x"] for r in plan["rows"]] == [5000, 7500, 10000, 12500] and plan["next"] == "s2"
    assert plan["rows"][0]["pose"]["piezo_y"] == 200 and plan["rows"][0]["pose"]["piezo_z"] == 10 and plan["by"] == "order"
    assert propose(bar, spacing=dict(piezo_x=3000.))["rows"][0]["pose"]["piezo_x"] == 5500
    assert propose([sample(0, 0.), sample(1, 100.), sample(2), sample(3)])["rows"][1]["pose"]["piezo_x"] == 300


def test_a_slot_number_places_each_sample_whatever_the_order():
    bar = [sample(0, 0., slot=1), sample(1, slot=4), sample(2, 2000., slot=2), sample(3, slot=3), sample(4)]
    plan = propose(bar, slot="Slot on bar")
    assert {r["name"]: r["pose"] and r["pose"]["piezo_x"] for r in plan["rows"]} == {"Film 1": 6000, "Film 3": 4000, "Film 4": None}
    assert "number" in plan["rows"][-1]["why"] and plan["next"] == "s3" and plan["by"] == "Slot on bar"
    bar[1]["md"]["columns"]["Slot on bar"] = "4"  # text from a sheet counts too
    assert propose(bar, slot="Slot on bar")["rows"][0]["pose"]["piezo_x"] == 6000


def test_the_huber_is_used_when_it_alone_differs():
    bar = [sample(0, 0., stage_x=1.), sample(1, 0., stage_x=3.5), sample(2)]
    plan = propose(bar)
    assert plan["step"] == dict(stage_x=2.5) and plan["units"] == dict(stage_x="mm")
    assert plan["rows"][0]["pose"]["stage_x"] == 6 and plan["rows"][0]["pose"]["piezo_x"] == 0


def test_positions_beyond_a_limit_are_named_and_not_ok():
    plan = propose([sample(0, 0.), sample(1, 2500.), *map(sample, range(2, 5))], limits=dict(piezo_x=(-1000., 6000.)))
    assert [r["ok"] for r in plan["rows"]] == [True, False, False] and plan["limits_known"]
    assert "Fine stage X 7500 µm is beyond the limit 6000" == plan["rows"][1]["why"]


@pytest.mark.parametrize("bar, kind", [([sample(0, 0.), sample(1)], {}), ([sample(0, 5.), sample(1, 5.), sample(2)], {}),
                                       ([sample(0, 0., slot=1), sample(1, 5., slot=1), sample(2, slot=2)], dict(slot="Slot on bar"))])
def test_a_line_needs_two_places_that_differ(bar, kind):
    with pytest.raises(ValueError):
        propose(bar, **kind)


def bar_in(lab, count=5, placed=2):
    ids = []
    for i in range(count):
        made = lab.do("add", name=f"Film {i}", new_holder="Bar", mount=True, **(dict(pose=dict(POSE, piezo_x=1000. * i)) if i < placed else {})) if not ids else \
            lab.do("add", name=f"Film {i}", holder_id=hid, **(dict(pose=dict(POSE, piezo_x=1000. * i)) if i < placed else {}))
        hid = made["holder_id"]
        ids.append(made["sample_id"])
    return hid, ids


def test_the_rest_is_saved_as_to_be_confirmed_until_someone_looks(lab):
    hid, ids = bar_in(lab)
    plan = lab.book.fill_bar(hid, {}, None, None, False)
    assert plan["next"] == ids[2] and all(not s["md"].get("to_confirm") for s in lab.book.read()["samples"])
    done = lab.book.fill_bar(hid, dict(piezo_x=(0., 3500.)), None, None, True)
    assert done["placed"] == 2 and [r["ok"] for r in done["rows"]] == [True, True, False]
    shown = {s["name"]: s for s in done["catalogue"]["samples"]}
    assert [shown[f"Film {i}"]["md"].get("to_confirm") for i in range(5)] == [None, None, True, True, None]
    assert shown["Film 4"]["nominal"].get("piezo_x") is None
    assert lab.worker.get_sample(ids[3]).runnable_position().piezo_x == 3000
    lab.do("confirm", samples=lab.versions(ids[2]))
    assert "to_confirm" not in lab.worker.get_sample(ids[2]).md and lab.worker.get_sample(ids[3]).md["to_confirm"]
    lab.on("place", ids[3], pose=POSE)
    assert "to_confirm" not in lab.worker.get_sample(ids[3]).md


def test_only_the_holder_on_the_stage_is_filled(lab):
    hid, _ = bar_in(lab)
    other = lab.do("holder", name="Other")["holder_id"]
    with pytest.raises(ValueError, match="on the stage"):
        lab.book.fill_bar(other, {}, None, None, False)
    lab.do("mount", holder_id=other, previous=hid)
    with pytest.raises(ValueError, match="on the stage"):
        lab.book.fill_bar(hid, {}, None, None, False)


def test_next_sample_moves_the_piezo_by_the_spacing_and_refuses_beyond_the_limit(lab, monkeypatch):
    hid, ids = bar_in(lab)
    acquire = switching(s="pass-1")
    acquire.bookmarks = lab.book
    acquire.options["bookmarks"] = True
    acquire.get_camera = lambda: None
    sent = acquire.backend.controls.submit_named = AsyncMock(return_value=dict(state="accepted"))
    monkeypatch.setattr("acquire.service.read_limits", lambda camera: dict(piezo_x=(0., 1500.)))
    with pytest.raises(Refused, match="Film 2: Fine stage X 2000 µm is beyond"):
        asyncio.run(acquire.post("fill-bar", dict(holder_id=hid, next=True)))
    sent.assert_not_awaited()
    monkeypatch.setattr("acquire.service.read_limits", lambda camera: dict(piezo_x=(-9999., 9999.)))
    asyncio.run(acquire.post("fill-bar", dict(holder_id=hid, next=True)))
    name, (pose,) = sent.await_args.args
    assert name == "move_stages" and pose["piezo_x"] == 2000.0


def test_back_moves_only_the_axes_that_differ_and_never_two_stages_at_once(monkeypatch):
    acquire = switching(s="pass-1")
    acquire.get_camera = lambda: None
    now = dict(piezo_x=100., piezo_y=50., piezo_z=5000., stage_x=1., stage_y=2., stage_z=3.)
    monkeypatch.setattr("acquire.service.read_pose", lambda camera: now)
    sent = acquire.backend.controls.submit_named = AsyncMock(return_value=dict(state="accepted"))

    def back(**pose):
        return asyncio.run(acquire.post("go-back", dict(pose=dict(now, **pose))))
    back(piezo_x=120., piezo_y=50.2)  # 0.2 µm is the readback flickering
    assert sent.await_args.args == ("move_stages", [{"piezo_x": 120.}])
    back(stage_x=1.5)
    assert sent.await_args.args == ("move_stages", [{"stage_x": 1.5}])
    back(piezo_x=0., stage_x=2.)  # the stages are stacked, so both go back together
    assert sent.await_args.args == ("move_stages", [{"piezo_x": 0., "stage_x": 2.}])
    with pytest.raises(Refused, match="there already"):
        back()
    assert sent.await_count == 3


def test_two_samples_trade_places_with_their_marks(lab):
    hid, ids = bar_in(lab, count=4, placed=2)
    lab.book.fill_bar(hid, dict(piezo_x=(-9999., 9999.)), None, None, True)
    lab.do("swap", samples=lab.versions(ids[1], ids[2]))
    one, two = (lab.worker.get_sample(i) for i in (ids[1], ids[2]))
    assert (one.runnable_position().piezo_x, two.runnable_position().piezo_x) == (2000, 1000)
    assert (one.piezo_x, two.piezo_x) == (2000, 1000) and one.md.get("to_confirm") and "to_confirm" not in two.md
    assert len(one.md["past_positions"]) == 1
    other = lab.do("holder", name="Other")["holder_id"]
    lab.do("assign", samples=lab.versions(ids[3]), holder_id=other)
    for pair in ((ids[0], ids[3]), (ids[0], ids[0])):
        with pytest.raises(ValueError):
            lab.do("swap", samples=lab.versions(*pair))
