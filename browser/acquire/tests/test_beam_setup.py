import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
import zlib

import numpy as np
import pytest

from acquire import addresses, beam_setup, beamline_status, readbacks
from acquire.beam_setup import CHECK_MM, PUBLISHED, REFERENCE, Pictures, Places, Reference, reminder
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
        self.plans, self.items, self.functions, self.status, self.keep_foils = plans, [], [], dict(IDLE), False

    async def get(self, path, body=None):
        if path == "status":
            return dict(self.status)
        if path == "task/result":
            return dict(status="completed", result=dict(success=True, return_value=dict(done=body["task_uid"])))
        listed = {p: ({"parameters": [{"name": "keep_foils"}]} if p == "setup_back" and self.keep_foils else {}) for p in self.plans}
        return {"plans/allowed": {"plans_allowed": listed}, "devices/allowed": {"devices_allowed": {}}}[path]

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
    assert run(rig.get("setup-state", {})) == dict(published=None, interrupted=None, places=[], keep_foils=False, steps={})
    rig.store.data[PUBLISHED] = json.dumps(dict(problem=""))
    rig.places().edit("save", dict(name="AgB"), POSE)
    state = run(rig.get("setup-state", {}))
    assert state["published"] == dict(problem="") and state["places"][0]["name"] == "AgB" and state["interrupted"] is None
    rig.store.data["swaxsstatus:direct_beam_shot"] = json.dumps(dict(active=False, step="done"))
    assert run(rig.get("setup-state", {}))["interrupted"] is None
    rig.store.data["swaxsstatus:direct_beam_shot"] = json.dumps(dict(active=True, step="beamstop out", kind="rod"))
    assert run(rig.get("setup-state", {}))["interrupted"]["step"] == "beamstop out"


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
    seen = dict(xbpm2_sum=1.5e5, xbpm3_sum=None, feedback_pitch=0.0, feedback_roll=1.0, saxs_z=5000.0, saxs_moving=0.0)
    monkeypatch.setattr(readbacks, "read_numbers", lambda pvs: seen if "xbpm2_sum" in pvs else dict.fromkeys(pvs))

    class Store3:
        def read(self, db, *keys):
            return [None] * len(keys)

    status = beamline_status.beamline_status(Store3())
    assert (status["xbpm2"], status["xbpm3"], status["feedback"]) == (1.5e5, None, dict(pitch=True, roll=False))
    assert (status["saxs_z"], status["saxs_moving"]) == (5000.0, True)  # done-moving 0 is moving
    seen.update(feedback_pitch=None, feedback_roll=None, saxs_moving=1.0, saxs_z=None)
    status = beamline_status.beamline_status(Store3())
    assert status["feedback"] == dict(pitch=None, roll=None) and (status["saxs_z"], status["saxs_moving"]) == (None, False)


def test_the_new_addresses_are_optional(book):
    table = {k: v for k, v in book.items()}
    assert addresses.check(table) is table
    assert addresses.check({**table, **{name: f"sim:{name}" for name in addresses.SETUP}})


def saved(z, at, **more):
    return dict(what="beamstop", at=at, z=z, by="staff", undone=False, **more)


def test_the_limit_is_one_constant_and_the_text_follows_the_distances():
    ref = dict(z=5000.0, at=1.0)
    assert CHECK_MM == 1.0
    assert reminder(5000.0 + CHECK_MM - 0.01, False, ref) is None and reminder(5000.0 - CHECK_MM + 0.01, False, ref) is None
    near = reminder(5000.0 + CHECK_MM + 0.01, False, ref)
    assert near["text"] == ("The SAXS detector moved from 5000.0 mm to 5001.0 mm since the beamstop was last set. "
                            "Ask staff to check it before measuring.")
    assert "from 5000.0 mm to 5001.8 mm" in reminder(5001.8, False, ref)["text"]
    assert "from 5000.0 mm to 5009.9 mm" in reminder(5009.9, False, ref)["text"]
    assert "from 5000 mm to 9200 mm since" in reminder(9200.0, False, ref)["text"]
    assert reminder(4990.0, False, ref)["now"] == 4990.0


def test_no_reminder_while_it_moves_without_a_reading_or_when_nothing_was_saved():
    ref = dict(z=5000.0, at=1.0)
    assert reminder(9200.0, True, ref) is None and reminder(9200.0, None, ref) is None
    assert reminder(None, False, ref) is None and reminder(9200.0, False, None) is None


def test_a_readback_that_flickers_around_the_limit_cannot_switch_it_on_and_off():
    ref, shown, seen = dict(z=5000.0, at=1.0), False, []
    for z in (5000.99, 5001.01, 5000.97, 5001.03, 5000.99, 5001.02, 5000.9, 5001.01):
        found = reminder(z, False, ref, shown)
        shown = found is not None
        seen.append(shown)
    assert seen == [False, True, True, True, True, True, True, True]  # on at the first reading above the limit, and it stays
    assert reminder(5000.79, False, ref, True) is None and reminder(5000.81, False, ref, True) is not None
    assert reminder(5000.99, False, ref, False) is None  # a reading just under the limit does not start it


def test_the_reference_is_the_last_saved_place_staff_said_is_fine_or_a_newer_save():
    client, published = MemoryRedis(), dict(saved=[dict(what="center", at=9.0), saved(5000.0, 10.0)])
    assert Reference(client).read(dict(saved=[])) is None  # nothing was ever saved
    assert Reference(client).read(published)["z"] == 5000.0
    assert json.loads(client.data[REFERENCE])["how"] == "saved"
    assert Reference(client).read(dict(saved=[])) ["z"] == 5000.0  # the worker keeps only 10 records: it is kept here, and survives a restart
    Reference(client).confirm(9200.0, "Ann")
    kept = Reference(client).read(published)
    assert (kept["z"], kept["by"], kept["how"]) == (9200.0, "Ann", "confirmed")
    assert Reference(client).read(dict(saved=[saved(9400.0, 1e12)]))["z"] == 9400.0  # saving at the new distance ends it
    taken = dict(saved=[dict(saved(9400.0, 1e12), undone=True)])
    assert Reference(client).read(taken) is None  # taken back


def test_the_status_carries_the_reminder_with_a_memory_against_flicker(rig):
    rig.store.data[PUBLISHED] = json.dumps(dict(saved=[saved(5000.0, 10.0)]))
    status = lambda z, moving=False: dict(saxs_z=z, saxs_moving=moving)
    check = lambda z, moving=False: run(rig.beamstop_check(status(z, moving)))
    assert check(5000.4) is None and check(5001.05)["now"] == 5001.05
    assert check(9200.0, True) is None and check(5000.9)["now"] == 5000.9  # still moving: nothing changes; 0.9 is above the release of 0.8
    assert check(5000.5) is None and check(5000.99) is None  # back near: off, and a reading just under the limit does not start it again
    assert check(None) is None
    rig.place_book.client = type("Broken", (), {"get": lambda s, k: (_ for _ in ()).throw(ConnectionError())})()
    rig.kept_reference = None
    assert check(9200.0) is None  # a dead Redis is no reminder, and no failure


def test_it_is_among_the_doubts_of_a_measurement_but_blocks_nothing(rig, monkeypatch):
    text = "The SAXS detector moved from 5000 mm to 9200 mm since the beamstop was last set. Ask staff to check it before measuring."
    monkeypatch.setattr(rig, "beamline_state", AsyncMock(return_value=dict(beamstop_check=dict(text=text))))
    assert run(rig.doubts([])) == [text[:-1]]
    monkeypatch.setattr(rig, "beamline_state", AsyncMock(return_value=dict(beamstop_check=None)))
    assert run(rig.doubts([])) == []


def test_staff_can_say_that_it_is_fine_here_and_it_is_kept_with_who(rig, monkeypatch):
    status = dict(saxs_z=9200.0, saxs_moving=False)
    monkeypatch.setattr(rig, "beamline_state", AsyncMock(return_value=status))
    rig.store.read = lambda db, *keys: ["Ann"] * len(keys) if db == 0 else rig.store.ask(db, *keys)
    rig.store.data[PUBLISHED] = json.dumps(dict(saved=[saved(5000.0, 10.0)]))
    assert run(rig.beamstop_check(status))["now"] == 9200.0
    run(rig.post("setup", dict(action="beamstop_fine")))
    assert run(rig.beamstop_check(status)) is None
    assert {k: v for k, v in json.loads(rig.place_book.client.data[REFERENCE]).items() if k != "at"} == dict(z=9200.0, by="Ann", how="confirmed")
    status.update(saxs_moving=True)
    with pytest.raises(Refused, match="moving"):
        run(rig.post("setup", dict(action="beamstop_fine")))


def test_the_page_understands_the_words_of_the_worker_for_the_beamstop(tmp_path):
    """The worker says "rod" when the rod is in, which the page once took for "not in"."""
    import shutil
    import subprocess
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    (tmp_path / "logic.mjs").write_text((Path(__file__).parents[1] / "setupLogic.js").read_text())
    cases = [("rod", 6.8, "in"), ("pin", 6.8, "in"), ("rod_removed", 11.8, "out"), ("displaced", 7.6, "in"), ("displaced", 9.9, "not at its saved place"), ("none", 0, "not in")]
    (tmp_path / "run.mjs").write_text("import { beamstopNow } from './logic.mjs';\nconsole.log(JSON.stringify([" + ",".join(
        f"beamstopNow({{kind: 'rod', state: '{s}', x: {x}, saved_x: 6.8}}).state" for s, x, _ in cases) + ", beamstopNow({error: 'x'}), beamstopNow(undefined)]));\n")
    out = json.loads(subprocess.run(["node", "run.mjs"], cwd=tmp_path, check=True, capture_output=True, text=True).stdout)
    assert out == [w for *_, w in cases] + [None, None]


def test_the_beamstop_goes_in_with_the_attenuation_kept_only_if_the_worker_can(rig):
    with pytest.raises(Refused, match="needs the new profile"):
        run(rig.post("setup", dict(action="beamstop_in")))
    assert not rig.worker.items
    rig.worker.keep_foils, rig.pictures.parameters = True, {}  # the worker was reloaded
    assert run(rig.get("setup-state", {}))["keep_foils"] is True
    run(rig.post("setup", dict(action="beamstop_in")))
    item = rig.worker.items[-1]
    assert (item["name"], item["args"], item["kwargs"]) == ("setup_back", [], dict(keep_foils=True))
    rig.backend.controls.command = None  # the first one has ended
    run(rig.post("setup", dict(action="back")))
    assert rig.worker.items[-1].get("kwargs") is None  # Finish takes the foils out


def test_the_checklist_is_ticked_for_everybody_and_can_be_started_over(rig, monkeypatch):
    rig.store.read = lambda db, *keys: ["Ann"] * len(keys) if db == 0 else rig.store.ask(db, *keys)
    steps = run(rig.post("setup", dict(action="step", n=3, done=True)))["steps"]
    assert steps["3"]["by"] == "Ann" and isinstance(steps["3"]["at"], float)
    run(rig.post("setup", dict(action="step", n=10, done=True)))
    assert sorted(run(rig.get("setup-state", {}))["steps"]) == ["10", "3"]
    assert sorted(run(rig.post("setup", dict(action="step", n=3, done=False)))["steps"]) == ["10"]  # a tick can be taken away
    for body in (dict(n=0, done=True), dict(n=16, done=True), dict(n="3", done=True), dict(n=3, done="yes"), dict(n=True, done=True)):
        with pytest.raises(Refused):
            run(rig.post("setup", dict(action="step", **body)))
    assert run(rig.post("setup", dict(action="steps_clear")))["steps"] == {}
    assert run(rig.get("setup-state", {}))["steps"] == {}


def test_a_picture_without_beam_is_never_a_basis_for_anything(tmp_path):
    """The worker marks them `dark`; a record without the key counts as dark. No prediction, no centre to offer."""
    import shutil
    import subprocess
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    (tmp_path / "logic.mjs").write_text((Path(__file__).parents[1] / "setupLogic.js").read_text())
    (tmp_path / "run.mjs").write_text("""import { predict, measuredCentre, isDark, stepLess } from './logic.mjs';
const real = { direct: false, dark: false, attenuation: 1e6, peak_rate: 1e4, energy: 16100, arc: 0, stop_x: 4.5, flux: 100 };
const status = { attenuation: 1e6, energy: 16100, waxs_arc: 0, xbpm3: 120 }, bs = { x: 4.5 };
const direct = { direct: true, centroid: [700, 800], dark: false }, cases = {
  real: predict(real, status, bs, 1e5), dark: predict({ ...real, dark: true }, status, bs, 1e5), nokey: predict({ ...real, dark: undefined }, status, bs, 1e5),
  morebeam: predict(real, { ...status, xbpm3: 201 }, bs, 1e5), samebeam: predict(real, { ...status, xbpm3: 199 }, bs, 1e5),
  centre: measuredCentre(direct), darkcentre: measuredCentre({ ...direct, dark: true }), nokeycentre: measuredCentre({ direct: true, centroid: [1, 2] }),
  isdark: [isDark(undefined), isDark({}), isDark({ dark: true }), isDark({ dark: false })], less: stepLess(1e6) };
console.log(JSON.stringify(cases));
""")
    out = json.loads(subprocess.run(["node", "run.mjs"], cwd=tmp_path, check=True, capture_output=True, text=True).stdout)
    assert out["real"] == 1e5 and out["samebeam"] == 1e5 and out["less"] == 1e5
    assert out["dark"] is None and out["nokey"] is None and out["morebeam"] is None
    assert out["centre"] == [700, 800] and out["darkcentre"] is None and out["nokeycentre"] is None
    assert out["isdark"] == [True, True, True, False]


def test_the_picture_comes_from_the_detector_when_the_worker_has_none(monkeypatch):
    data = np.zeros((619, 1475), dtype="int32")
    data[580, 1072], data[300, 700] = 1824503, 40
    last = dict(uid="u1", at=5.0, peak_rate=20.0, exposure=2.0, peak=[700.0, 300.0])
    redis = MemoryRedis()
    redis.set(PUBLISHED, json.dumps(dict(last=dict(waxs=last), no_picture="The picture of pil900KW could not be read. file: PermissionError")))
    store = beamline_status.StatusStore(lambda db: redis)
    monkeypatch.setattr(addresses.BOOK, "table", {"waxs_picture": "somewhere"})
    monkeypatch.setattr(beam_setup.ca, "use_initial_context", lambda: None)
    asked = []
    monkeypatch.setattr(beam_setup, "caget", lambda *a, **k: asked.append(a) or np.rot90(data).ravel())
    pictures = Pictures()
    for _ in range(2):
        found = pictures.read(store, "waxs", {})
    assert len(asked) == 1 and found["uid"] == "u1" and found["top"] == 40 and found["top_at"] == [700, 300]  # not the hot pixel
    last.update(uid="u3", peak_rate=1824503 / 2, peak=[1072.0, 580.0])  # a worker that still counts the hot pixel
    redis.set(PUBLISHED, json.dumps(dict(last=dict(waxs=last))))
    assert pictures.read(store, "waxs", {})["top_at"] == [700, 300]
    last.update(uid="u2", peak_rate=99.0)
    redis.set(PUBLISHED, json.dumps(dict(last=dict(waxs=last), no_picture="The picture of pil900KW could not be read. file: PermissionError")))
    with pytest.raises(Refused, match="another picture since.*PermissionError"):
        pictures.read(store, "waxs", {})
