import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
import zlib

import numpy as np
import pytest

from acquire import addresses, beam_setup, beamline_status, readbacks
from acquire.beam_setup import PUBLISHED, Pictures, Places
from acquire.commissioning import Commissioning, Refused
from acquire.service import Acquisition
from acquire.tests.memory_redis import MemoryRedis
from acquire.user_controls import UserControls

POSE = dict(piezo_x=1.0, piezo_y=2.0, piezo_z=3.0, stage_x=4.0, stage_y=5.0, stage_z=6.0, piezo_th=0.0)
SETUP_PLANS = ("setup_energy", "setup_shot", "setup_direct_beam", "setup_move", "setup_scan_beamstop", "setup_back",
               "feedback_on", "feedback_off", "move_stages")
IDLE = dict(manager_state="idle", re_state="idle", worker_environment_state="idle", worker_environment_exists=True, running_item_uid=None)


class Worker:
    def __init__(self, plans=SETUP_PLANS):
        self.plans, self.items, self.functions, self.status = plans, [], [], dict(IDLE)

    async def get(self, path, body=None):
        if path == "status":
            return dict(self.status)
        if path == "task/result":
            return dict(status="completed", result=dict(success=True, return_value=dict(done=body["task_uid"])))
        return {"plans/allowed": {"plans_allowed": {p: {} for p in self.plans}}, "devices/allowed": {"devices_allowed": {}}}[path]

    async def post(self, path, body):
        self.functions.append(body["item"])
        return {"task_uid": body["item"]["name"]}

    async def immediate(self, item):
        self.items.append(item)
        return {"item": {"item_uid": "u"}}


class Store:
    def __init__(self):
        self.data = {}

    def ask(self, db, *keys):
        return [json.loads(self.data[k]) if k in self.data else None for k in keys]

    def raw(self, db, *keys):
        return [self.data.get(k) for k in keys]

    def read(self, db, *keys):
        return self.ask(db, *keys)

    def put(self, det, image, **info):
        key = f"{PUBLISHED}:image:{det}"
        self.data[key] = zlib.compress(np.asarray(image, "<i4").tobytes())
        self.data[key + ":info"] = json.dumps(dict(shape=list(image.shape), dtype="int32", uid="u1", at=1.0, **info))


@pytest.fixture
def rig(monkeypatch):
    worker = Worker()
    controls = Commissioning(worker.get, worker.immediate)
    backend = SimpleNamespace(controls=controls, queue_controls=None)
    acq = Acquisition(backend, {})
    acq.controls, acq.store, acq.place_book = UserControls(backend, worker.get, worker.post), Store(), Places(MemoryRedis())
    acq.beamline = dict(energy=16000.0)
    monkeypatch.setattr(acq, "refuse_direct_beam", AsyncMock())
    monkeypatch.setattr(acq, "beamline_state", AsyncMock(return_value=dict(energy=16000.0)))
    monkeypatch.setattr(acq, "current_pose", AsyncMock(return_value=dict(POSE)))
    acq.worker = worker
    return acq


def run(work):
    return asyncio.run(work)


def test_places_are_kept_renamed_and_deleted():
    book = Places(MemoryRedis())
    yag = book.edit("save", dict(name=" YAG "), POSE)[0]
    assert yag["name"] == "YAG" and yag["pose"] == POSE
    with pytest.raises(Refused, match="called yag already"):
        book.edit("save", dict(name="yag"), POSE)
    with pytest.raises(Refused, match="Enter name"):
        book.edit("save", dict(name=" "), POSE)
    moved = dict(POSE, stage_x=9.0)
    assert book.edit("save", dict(id=yag["id"]), moved)[0]["pose"] == moved and book.edit("save", dict(name="AgB"), POSE)[1]["name"] == "AgB"
    with pytest.raises(Refused, match="agb already"):
        book.edit("rename", dict(id=yag["id"], name="agb"), None)
    assert [p["name"] for p in book.edit("rename", dict(id=yag["id"], name="Screen"), None)] == ["Screen", "AgB"]
    assert [p["name"] for p in book.edit("delete", dict(id=yag["id"]), None)] == ["AgB"]
    for op in ("delete", "rename", "save"):
        with pytest.raises(Refused, match="no longer"):
            book.edit(op, dict(id=yag["id"], name="x"), POSE)
    book.edit("delete", dict(id=book.read()[0]["id"]), None)
    for n in range(beam_setup.MOST_PLACES):
        book.edit("save", dict(name=f"p{n}"), POSE)
    with pytest.raises(Refused, match="too many"):
        book.edit("save", dict(name="one more"), POSE)


def test_places_save_both_stages_and_go_moves_only_what_differs(rig):
    places = lambda body: run(rig.post("setup", dict(action="place", **body)))["places"]
    here = places(dict(op="save", name="YAG"))[0]
    assert here["pose"] == {k: v for k, v in POSE.items() if k != "piezo_th"}
    rig.current_pose.return_value = dict(POSE, piezo_x=500.0, stage_z=6.0001)
    rig.go_back = AsyncMock(return_value="sent")
    assert run(rig.post("setup", dict(action="place", op="go", id=here["id"]))) == "sent"
    assert rig.go_back.await_args.args[0] == dict(pose=here["pose"])
    rig.current_pose.return_value = dict(POSE, stage_y=None)
    with pytest.raises(Refused, match="cannot be read"):
        places(dict(op="save", name="blank"))
    with pytest.raises(Refused, match="Unknown place"):
        places(dict(op="clear"))


def test_a_place_is_gone_to_by_a_move_of_both_stages(monkeypatch, rig):
    rig.get_camera = lambda: None
    monkeypatch.setattr("acquire.service.read_pose", lambda camera: dict(POSE, piezo_x=100.0, stage_x=4.0004))
    place = rig.places().edit("save", dict(name="YAG"), {k: v for k, v in POSE.items() if k != "piezo_th"})[0]
    run(rig.post("setup", dict(action="place", op="go", id=place["id"])))
    assert rig.worker.items[-1]["name"] == "move_stages" and rig.worker.items[-1]["args"] == [dict(piezo_x=1.0)]


@pytest.mark.parametrize("body, plan, args, kwargs", [
    (dict(action="energy", energy=16150), "setup_energy", [16150], None),
    (dict(action="shot", det="both", exposure=0.5), "setup_shot", ["both", 0.5], None),
    (dict(action="shot", det="saxs", exposure=2, attenuation=1e6, label=" blank "), "setup_shot", ["saxs", 2], dict(attenuation=1e6, label="blank")),
    (dict(action="direct_beam", det="waxs", exposure=0.1), "setup_direct_beam", ["waxs", 0.1], None),
    (dict(action="move", axis="rod_x", value=3.25), "setup_move", ["rod_x", 3.25], None),
    (dict(action="scan", det="saxs"), "setup_scan_beamstop", ["saxs"], None),
    (dict(action="back"), "setup_back", [], None),
    (dict(action="feedback", on=True), "feedback_on", [], None),
    (dict(action="feedback"), "feedback_off", [], None),
])
def test_each_step_sends_the_plan_of_the_contract(rig, body, plan, args, kwargs):
    run(rig.post("setup", body))
    item = rig.worker.items[-1]
    assert (item["name"], item["args"], item.get("kwargs")) == (plan, args, kwargs)


@pytest.mark.parametrize("body, why", [
    (dict(action="energy", energy="16150"), "Energy must be"),
    (dict(action="energy", energy=3000), "need different mirrors"),
    (dict(action="shot", det="pin", exposure=1), "Choose SAXS or WAXS, or both"),
    (dict(action="shot", det="saxs", exposure=0), "Exposure must be"),
    (dict(action="shot", det="saxs", exposure=1, attenuation=0.5), "Attenuation must be"),
    (dict(action="shot", det="saxs", exposure=1, label="x" * 81), "up to 80"),
    (dict(action="direct_beam", det="both", exposure=1), "Choose SAXS or WAXS"),
    (dict(action="move", axis="pin_z", value=1), "Choose a beamstop axis"),
    (dict(action="move", axis="rod_x", value=float("nan")), "Position must be"),
    (dict(action="other"), "Unknown setup action"),
])
def test_a_wrong_request_is_refused_before_the_worker_hears_of_it(rig, body, why):
    with pytest.raises(Refused, match=why):
        run(rig.post("setup", body))
    assert not rig.worker.items


def test_a_plan_the_worker_does_not_offer_is_said_so_and_a_busy_worker_is_waited_for(rig):
    rig.worker.plans = ("move_stages",)
    with pytest.raises(Refused, match="does not offer setup_shot yet"):
        run(rig.post("setup", dict(action="shot", det="saxs", exposure=1)))
    rig.worker.plans, rig.backend.controls.caps = SETUP_PLANS, None
    rig.worker.status = dict(IDLE, re_state="running", manager_state="executing_queue")
    with pytest.raises(Refused, match="queue is running"):
        run(rig.post("setup", dict(action="back")))


def test_a_direct_beam_held_by_hand_stops_every_plan(monkeypatch, rig):
    monkeypatch.setattr(rig, "refuse_direct_beam", AsyncMock(side_effect=Refused("The fast shutter is held open by hand. Close it first")))
    with pytest.raises(Refused, match="held open"):
        run(rig.post("setup", dict(action="move", axis="rod_x", value=1)))


def test_functions_are_called_in_the_background_with_checked_arguments(rig):
    out = run(rig.post("setup", dict(action="save_center", det="saxs", x=738.5, y=480)))
    assert out == dict(result=dict(done="setup_save_center")) and rig.worker.functions[-1] == dict(
        item_type="function", name="setup_save_center", kwargs=dict(det="saxs", x=738.5, y=480))
    for action, name in (("save_beamstop", "setup_save_beamstop"), ("waxs_here", "setup_waxs_beamstop_here"), ("undo", "setup_undo")):
        run(rig.post("setup", dict(action=action)))
        assert rig.worker.functions[-1]["name"] == name
    run(rig.post("setup", dict(action="snapshot", name="setup 16150 eV")))
    assert rig.worker.functions[-1]["kwargs"] == dict(name="setup 16150 eV", note="")
    for body in (dict(action="save_center", det="saxs", x=-1, y=3), dict(action="save_center", det="saxs", x=1),
                 dict(action="snapshot", name=""), dict(action="save_center", det="pin", x=1, y=1)):
        with pytest.raises(Refused):
            run(rig.post("setup", body))
    rig.controls = None
    with pytest.raises(Refused, match="cannot be called"):
        run(rig.post("setup", dict(action="undo")))


def test_the_state_is_what_the_worker_published_and_the_places(rig):
    assert run(rig.get("setup-state", {})) == dict(published=None, places=[])
    rig.store.data[PUBLISHED] = json.dumps(dict(problem=""))
    rig.places().edit("save", dict(name="AgB"), POSE)
    state = run(rig.get("setup-state", {}))
    assert state["published"] == dict(problem="") and state["places"][0]["name"] == "AgB"


def test_a_picture_is_cut_to_the_view_and_blocks_keep_the_largest_count():
    image = np.full((1000, 1200), 3, "<i4")
    image[500, 700], image[0, :] = 999999, -1
    store, pictures = Store(), Pictures()
    with pytest.raises(Refused, match="no setup picture of the SAXS"):
        pictures.read(store, "saxs", {})
    store.put("saxs", image)
    whole = pictures.read(store, "saxs", {})
    assert whole["shape"] == [1000, 1200] and whole["block"] == 2 and (whole["top"], whole["top_at"]) == (999999, [700, 500])
    z = np.array(whole["z"])
    assert z.shape == (500, 600) and z[250, 350] == 999999 and z[0, 0] == 3 and z.max() == 999999
    assert (z == -1).sum() == 0 and pictures.read(store, "saxs", dict(cells=100))["block"] == 12
    part = pictures.read(store, "saxs", dict(x0=690, x1=710, y0=490, y1=510))
    assert part["block"] == 1 and part["x0"] == 690 and np.array(part["z"]).shape == (20, 20) and np.array(part["z"])[10, 10] == 999999
    row = pictures.read(store, "saxs", dict(x0=0, x1=10, y0=0, y1=1))
    assert set(sum(row["z"], [])) == {-1}
    edge = pictures.read(store, "saxs", dict(x0=5000, y0=-5, x1=-3))
    assert edge["x0"] == 1199 and edge["y0"] == 0 and np.array(edge["z"]).shape[1] == 1


def test_the_picture_is_read_again_only_when_the_worker_made_a_new_one(monkeypatch):
    store, pictures, reads = Store(), Pictures(), []
    store.put("waxs", np.ones((20, 30)))
    real = zlib.decompress
    monkeypatch.setattr(zlib, "decompress", lambda raw: reads.append(1) or real(raw))
    pictures.read(store, "waxs", {})
    pictures.read(store, "waxs", dict(x0=3))
    assert len(reads) == 1
    store.data[f"{PUBLISHED}:image:waxs:info"] = json.dumps(dict(shape=[20, 30], uid="u2", at=2.0))
    pictures.read(store, "waxs", {})
    assert len(reads) == 2


def test_the_page_reads_monitors_and_feedback_where_zero_means_on(monkeypatch):
    values = dict.fromkeys((*addresses.STATUS, *readbacks.FOILS))
    monkeypatch.setattr(readbacks, "read_many", lambda pvs: values)
    seen = dict(xbpm2_sum=1.5e5, xbpm3_sum=None, feedback_pitch=0.0, feedback_roll=1.0)
    monkeypatch.setattr(readbacks, "read_numbers", lambda pvs: seen if "xbpm2_sum" in pvs else dict.fromkeys(pvs))

    class Store3:
        def read(self, db, *keys):
            return [None] * len(keys)

    status = beamline_status.beamline_status(Store3())
    assert (status["xbpm2"], status["xbpm3"], status["feedback"]) == (1.5e5, None, dict(pitch=True, roll=False))
    seen.update(feedback_pitch=None, feedback_roll=None)
    assert beamline_status.beamline_status(Store3())["feedback"] == dict(pitch=None, roll=None)


def test_the_new_addresses_are_optional(book):
    table = {k: v for k, v in book.items()}
    assert addresses.check(table) is table
    assert addresses.check({**table, **{name: f"sim:{name}" for name in addresses.SETUP}})
