import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from acquire import exchanger, planner
from acquire.commissioning import Commissioning, Refused
from acquire.exchanger import Notes, Tracker, view
from acquire.planner import measure_bars
from acquire.samples import PREFIX, SampleBook
from acquire.service import Acquisition
from acquire.tests.memory_redis import MemoryRedis
from acquire.user_controls import UserControls

IDLE = dict(manager_state="idle", re_state="idle", worker_environment_state="idle", worker_environment_exists=True, running_item_uid=None)


def reading(**change):
    base = dict(state="idle", step="", progress=None, slot=3, gripper=0, slots={n: "full" for n in range(1, 9)}, safe=True, ready=True, why_not="",
                control=False, homed=True, result=dict(count="12", ok=True, reason=""))
    base["slots"][3] = "empty"
    return dict(base, **change)


def catalogue(*bars, mounted=None):
    return dict(holders=[dict(id=f"h{n}", name=f"Bar {n}", place=n if n else None) for n in bars], mounted=mounted)


def run(work):
    return asyncio.run(work)


def test_the_controllers_words_for_a_step_are_taken_for_the_right_step():
    words = {"Pickup the Sample": "pick", "Arm over the platform": "over", "Enable the Smaracts and Huber Stage": "enable", "Home the Smaracts": "home",
             "Place sample at the platform": "place", "Fold the arms under": "fold", "Move back arm under platform": "return_under",
             "Retrieve the Sample": "return_take", "Put it back on garage": "return_put", "": None, "something new": None}
    assert {text: exchanger.step_key(text) for text in words} == words


def test_the_progress_covers_the_whole_exchange_and_never_goes_back():
    tracker, both = Tracker(), {"prepare", "return", "load", "finish"}
    assert tracker.update(reading(), both) is None  # nothing moves: nothing to show
    first = tracker.update(reading(state="returning", step="Retrieve the Sample"), both, now=100)
    assert 0.1 < first["fraction"] < 0.3 and first["half"] == pytest.approx(65 / 165)  # the first half is the bar going back
    # the controller's own percent counts the whole command and is used; a smaller one later does not take the bar back
    ahead = tracker.update(reading(state="loading", step="Home the Smaracts", progress=60), both, now=140)
    assert ahead["fraction"] == 0.6
    assert tracker.update(reading(state="loading", step="Home the Smaracts", progress=40), both, now=141)["fraction"] == 0.6
    assert tracker.update(reading(state="loading", step="Fold the arms under", progress=100), both, now=150)["fraction"] == 0.99  # done only when it says so
    assert tracker.update(reading(), both) is None and tracker.fraction is None  # the next exchange starts again at 0
    only_load = tracker.update(reading(state="loading", step="Home the Smaracts"), {"prepare", "load", "finish"}, now=10)
    assert only_load["half"] is None and only_load["total"] == 120


def test_the_time_left_is_said_in_words():
    assert [exchanger.time_words(s) for s in (3, 30, 59, 61, 100, 175)] == ["a few seconds left", "less than a minute left", "less than a minute left",
                                                                            "about 1 minute left", "about 2 minutes left", "about 3 minutes left"]
    tracker = Tracker()
    tracker.update(reading(state="loading", step="Pickup the Sample"), {"prepare", "load", "finish"}, now=0)
    slow = tracker.update(reading(state="loading", step="Pickup the Sample", progress=20), {"prepare", "load", "finish"}, now=60)
    assert slow["left"] == pytest.approx(240)  # a pace of 20 % a minute: the guess follows what is seen


def test_one_sentence_says_safe_to_run_only_when_everything_is_known_and_good():
    book, notes = catalogue(1, 2, 3, mounted="h3"), {}
    pumped, vented = dict(chamber=dict(state="pumped")), dict(chamber=dict(state="vented"))
    say = lambda status=pumped, **c: view(reading(**c), book, notes, status=status)["safe"]
    assert say() == dict(ok=True, level="ok", text="Safe to run: Bar 3 is on the stage.")
    empty = view(reading(slot=0), catalogue(1, 2, 3), notes, status=pumped)["safe"]  # all is right, only no bar is there: not "safe to run"
    assert empty == dict(ok=False, level="info", text="The exchanger is ready, but no bar is on the stage. Load one.")
    assert say(slot=0)["text"] == "Safe to run: Bar 3 is on the stage. It was put there by hand."  # the exchanger sees an empty stage, somebody said Bar 3
    assert say(slot=None)["text"] == "Not safe to run: Bar 3 was said to be on the stage, but the exchanger cannot tell. Ask staff."  # a click is not a measurement
    assert view(reading(slot=None), catalogue(1, 2, 3), notes, status=pumped)["safe"]["text"] == "Not safe to run: nobody knows which bar is on the stage. Ask staff."
    assert say(safe=False, why_not="the arm is not folded away")["text"] == "Not safe to run: the arm is not folded away."
    assert say(safe=None)["level"] == "bad"  # the arm is only known to be away when the controller says so
    assert say(state="loading")["text"] == "Not safe to run: the sample exchanger is moving."
    assert say(state="fault")["text"] == "Not safe to run: the sample exchanger stopped. Ask staff."
    assert say(control=True)["text"].startswith("Not safe to run: the sample exchanger still has control")
    assert say(state=None)["text"] == "Not safe to run: the sample exchanger cannot be read."
    assert say(gripper=None)["text"] == "Not safe to run: nobody knows whether the gripper holds a bar. Ask staff."  # after a fault or Recover it is never green
    assert say(gripper=1)["text"] == "Not safe to run: Bar 1 is in the gripper. Ask staff."
    assert say(vented)["text"] == "Not safe to run: the chamber is vented. Pump it first."
    assert not view(reading(slot=3), catalogue(1, 2, mounted="h2"), notes, status=pumped)["safe"]["ok"]  # no bar is kept in place 3
    conflict = view(reading(slot=3), catalogue(1, 2, 3, mounted="h2"), notes, status=pumped)["safe"]  # before the list is made to agree
    assert not conflict["ok"] and "Bar 3 (place 3)" in conflict["text"] and "has Bar 2" in conflict["text"]
    pending = view(reading(), dict(book, homing=dict(pending=True)), notes, status=pumped)["safe"]
    assert not pending["ok"] and "homed" in pending["text"]
    nameless = view(reading(slot=5), book, notes, status=pumped)["safe"]
    assert not nameless["ok"] and "no bar is kept in place 5" in nameless["text"]


def test_what_the_exchanger_measured_beats_what_somebody_clicked_and_both_are_said():
    book = catalogue(1, 2, 3, mounted="h2")  # somebody said Bar 2, the exchanger has Bar 3 on the stage
    edit, told, truth = exchanger.reconcile(reading(slot=3), book, {})
    assert edit == dict(op="mount", holder_id="h3", previous="h2") and truth == dict(slot=3, mounted="h3")
    assert "Bar 2 is on the stage" in told["text"] and "Bar 3 (place 3)" in told["text"] and "tell staff" in told["text"]
    # nothing to say when the exchanger moved the bar itself, and nothing to do when they agree
    assert exchanger.reconcile(reading(slot=3), book, dict(truth=dict(slot=1, mounted="h1")))[1] is None
    assert exchanger.reconcile(reading(slot=3), catalogue(1, 2, 3, mounted="h3"), {}) == (None, None, dict(slot=3, mounted="h3"))
    # somebody clicks again while the exchanger has not moved: overruled again, with the sentence
    assert exchanger.reconcile(reading(slot=3), book, dict(truth=dict(slot=3, mounted="h3")))[1]["text"]
    # an empty stage: a bar the exchanger returned is gone; one that somebody put there by hand since stays
    assert exchanger.reconcile(reading(slot=0), book, dict(truth=dict(slot=3, mounted="h3")))[0] == dict(op="unmount", previous="h2")
    assert exchanger.reconcile(reading(slot=0), book, dict(truth=dict(slot=0, mounted=None)))[0] is None
    # nothing is decided while it moves or when nothing was measured
    assert exchanger.reconcile(reading(state="loading", slot=3), book, {}) == (None, None, None)
    assert exchanger.reconcile(reading(slot=None), book, {}) == (None, None, None)
    # a place without a bar: the list says no bar
    assert exchanger.reconcile(reading(slot=5), book, {})[0] == dict(op="unmount", previous="h2")
    truth = lambda r, b, n={}: exchanger.stage_truth(r, b, n)
    assert truth(reading(slot=3), catalogue(1, 3, mounted="h3"))["kind"] == "bar"
    assert truth(reading(slot=0), catalogue(1, 3, mounted="h1"))["kind"] == "hand" and "by hand" in truth(reading(slot=0), catalogue(1, 3, mounted="h1"))["text"]
    assert truth(reading(slot=None), catalogue(1, 3, mounted="h1"))["kind"] == "claimed"
    assert truth(reading(slot=None), catalogue(1, 3))["kind"] == "unknown" and truth(reading(slot=0), catalogue(1, 3))["kind"] == "empty"
    assert truth(reading(slot=5), catalogue(1, 3))["kind"] == "nameless" and truth(reading(state="held"), catalogue(1, 3))["kind"] == "moving"


def test_the_garage_shows_the_places_and_points_out_what_does_not_fit():
    book = catalogue(1, 2, 3, 4, 6, 7, 8, mounted="h3")
    seen = view(reading(slots={**reading()["slots"], 2: "empty", 5: "full"}), book, {})
    assert [(p["place"], p["row"], p["column"]) for p in seen["places"]][:4] == [(1, 0, 0), (2, 0, 1), (3, 1, 0), (4, 1, 1)]
    assert seen["places"][2]["on_stage"] and seen["places"][0]["holder_id"] == "h1"
    assert seen["mismatches"] == ["Place 2 looks empty to the exchanger, but Bar 2 is kept there. Look in the garage, or take the bar out of this place",
                                  "Place 5 holds something, but no bar is kept in it. Choose the bar for this place"]
    assert view(reading(), book, {})["mismatches"] == [m for m in seen["mismatches"] if "Place 2" not in m]


def test_the_banner_names_the_bars_and_says_who_owns_the_stages():
    book, notes = catalogue(2, 5, mounted="h2"), dict(now=dict(back="h2", to="h5"))
    out = view(reading(state="returning", slot=2, step="Move back arm under platform"), book, notes, tracker=Tracker())["exchange"]
    assert out["title"] == "The sample exchanger is changing the bar: Bar 2 goes back, Bar 5 comes"
    assert out["sentence"] == "Moving the arm under the stage…" and "belong to the exchanger" in out["owns"]
    assert exchanger.blocker(view(reading(state="returning", slot=2), book, notes)) .startswith("The sample exchanger is changing the bar: Bar 2 goes back")
    queue = view(reading(state="loading", slot=0), book, {}, running=dict(holder_id="h5"))["exchange"]  # started by the queue
    assert queue["title"] == "The sample exchanger is loading the bar: Bar 5 comes"
    fault = view(reading(state="fault", gripper=2, slot=None, result=dict(count="13", ok=False, reason="grip lost")), book, notes)["exchange"]
    assert fault["sentence"] == "Something went wrong: grip lost." and fault["stopped"]
    assert fault["known"] == "Bar 5: not known, staff must look. Bar 2 is in the gripper. Nobody knows which bar is on the stage"
    assert fault["title"].startswith("The sample exchanger stopped while changing the bar")
    assert view(reading(state="fault", gripper=None, slot=0), book, notes)["exchange"]["known"] == "Bar 5: not known, staff must look. Bar 2: not known, staff must look. Nobody knows whether the gripper holds a bar. The stage is empty"
    assert exchanger.blocker(view(reading(), book, {})) == "" and exchanger.blocker(dict(configured=False)) == ""
    held = view(reading(state="held", slot=2), book, notes)["exchange"]
    assert held["held"] and held["sentence"].startswith("On hold") and not held["loud"]
    tracker = Tracker()
    view(reading(state="held", slot=2), book, notes, tracker=tracker, now=0)
    long = view(reading(state="held", slot=2), book, notes, tracker=tracker, now=300)["exchange"]  # forgotten: louder after some minutes
    assert long["loud"] and "on hold for about 5 minutes" in long["sentence"] and long["report"][1]["text"].startswith("The arm is parked half way")


def test_the_confirmation_about_the_stage_is_asked_again_after_every_venting():
    notes = Notes(MemoryRedis())
    assert not exchanger.stage_confirmed(notes.read())
    notes.confirm_stage("Ann")
    assert exchanger.stage_confirmed(notes.read()) and notes.read()["stage"]["by"] == "Ann"
    notes.watch_chamber("pumped")
    assert exchanger.stage_confirmed(notes.read())
    notes.watch_chamber("venting")  # while it is vented, and when it is pumped again, the old answer does not count
    assert not exchanger.stage_confirmed(notes.read())
    notes.watch_chamber("pumped")
    assert not exchanger.stage_confirmed(notes.read())
    notes.confirm_stage("Bo")
    assert exchanger.stage_confirmed(notes.read()) and Notes(notes.client).read()["stage"]["by"] == "Bo"  # kept for every window and restart


def test_the_homing_question_is_remembered_with_who_and_when_until_it_is_answered(rig):
    book = rig.samples()
    book.edit(dict(op="homing", done=False, by="Ann"))
    homing = book.read()["homing"]
    assert homing["pending"] and homing["by"] == "Ann" and homing["at"] > 0
    book.edit(dict(op="homing", done=True, by="Bo"))
    assert not book.read()["homing"]["pending"] and book.read()["homing"]["by"] == "Bo"
    book.edit(dict(op="homing", done=False, by="Ann"))
    book.edit(dict(op="homing", done=None))  # the exchanger homes in every exchange
    assert book.read()["homing"] is None


def test_the_first_reason_why_a_bar_may_not_be_loaded_is_said():
    ok = view(reading(), catalogue(1, 3, mounted="h3"), dict(stage=dict(by="a", at=1)))
    status = dict(chamber=dict(state="pumped"), shutters=dict(photon="closed", fast="closed"), scan=None)
    assert exchanger.preflight(ok, status, True) == ""
    assert "special stage" in exchanger.preflight(view(reading(), catalogue(3, mounted="h3"), {}), status, True)
    assert exchanger.preflight(ok, dict(status, chamber=dict(state="vented")), True) == "The sample chamber must be pumped first (it is vented)."
    assert "scan or the queue" in exchanger.preflight(ok, dict(status, scan=dict(plan="count")), True)
    assert "queue is running" not in exchanger.preflight(ok, status, True) and "scan or the queue" in exchanger.preflight(ok, status, False)
    assert exchanger.preflight(ok, dict(status, shutters=dict(photon="open", fast="closed")), True) == "The photon shutter must be closed first."
    assert exchanger.preflight(ok, dict(status, shutters=dict(photon="closed", fast="open")), True) == "The fast shutter must be closed first."
    assert exchanger.preflight(view(reading(state="loading"), catalogue(3), dict(stage=dict(by="a", at=1))), status, True) == "The sample exchanger is moving."
    assert exchanger.preflight(view(reading(state="fault"), catalogue(3), dict(stage=dict(by="a", at=1))), status, True) == "The sample exchanger stopped. Ask staff."
    assert exchanger.preflight(view(reading(ready=False, why_not="the stage is not at the exchange position"), catalogue(3), dict(stage=dict(by="a", at=1))), status, True) == \
        "The exchanger is not ready: the stage is not at the exchange position. Nothing was moved. Ask staff."  # said before the load, not after
    full = view(reading(slots={**reading()["slots"], 1: "empty"}), catalogue(1, 3, mounted="h3"), dict(stage=dict(by="a", at=1)))
    assert "place 1 is empty" in exchanger.preflight(full, status, True, holder=dict(name="Bar 1", place=1))
    assert exchanger.preflight(view(reading(gripper=None), catalogue(3, mounted="h3"), dict(stage=dict(by="a", at=1))), status, True) == "Nobody knows whether the gripper holds a bar. Ask staff."
    assert exchanger.preflight(dict(configured=False), status, True) == "The sample exchanger is not set up here."


class Worker:
    def __init__(self):
        self.items, self.functions, self.status = [], [], dict(IDLE)

    async def get(self, path, body=None):
        if path == "status":
            return dict(self.status)
        if path == "task/result":
            return dict(status="completed", result=dict(success=True, return_value="done"))
        return {"plans/allowed": {"plans_allowed": {p: {} for p in ("exchange_holder", "return_holder", "mv")}}, "devices/allowed": {"devices_allowed": {}}}[path]

    async def post(self, path, body):
        self.functions.append(body["item"]["name"])
        return {"task_uid": body["item"]["name"]}

    async def immediate(self, item):
        self.items.append(item)
        return {"item": {"item_uid": "u"}}


@pytest.fixture
def rig(monkeypatch):
    worker, redis = Worker(), MemoryRedis()
    redis.set(PREFIX + "schema_version", "1")
    book = SampleBook(redis)
    controls = Commissioning(worker.get, worker.immediate)
    backend = SimpleNamespace(controls=controls, queue_controls=None, refresh=AsyncMock(), state=dict(idle=True, running_item=None, queue=[], history=[], errors={}))
    acq = Acquisition(backend, {})
    acq.bookmarks, acq.controls, acq.worker = book, UserControls(backend, worker.get, worker.post), worker
    acq.exchange_notes_book = Notes(MemoryRedis())
    acq.place_book = SimpleNamespace(client=acq.exchange_notes_book.client, close=lambda: None)
    controls.busy_with = acq.exchange_blocker
    ids = {}
    for n in (1, 2, 3):
        ids[n] = book.edit(dict(op="holder", name=f"Bar {n}"))["holder_id"]
    book.edit(dict(op="mount", holder_id=ids[3], previous=None))
    for n in (1, 3):
        book.edit(dict(op="bar_place", holder_id=ids[n], place=n))
    acq.ids, acq.now = ids, [reading()]
    monkeypatch.setattr(exchanger, "read", lambda: acq.now[0])
    monkeypatch.setattr(acq, "beamline_state", AsyncMock(return_value=dict(chamber=dict(state="pumped"), shutters=dict(photon="closed", fast="closed"), scan=None)))
    return acq


def test_a_bar_is_loaded_by_a_plan_after_the_confirmation_and_the_exchanger_is_watched(rig):
    with pytest.raises(Refused, match="special stage"):
        run(rig.post("exchanger", dict(action="load", holder_id=rig.ids[1])))
    run(rig.post("exchanger", dict(action="stage_ok", confirmed=True)))
    with pytest.raises(Refused, match="Bar 2 is in no place"):
        run(rig.post("exchanger", dict(action="load", holder_id=rig.ids[2])))
    assert "on the stage already" in run(rig.post("exchanger", dict(action="load", holder_id=rig.ids[3])))["message"]  # nothing to do is no error
    assert not rig.worker.items
    run(rig.post("exchanger", dict(action="load", holder_id=rig.ids[1])))
    assert rig.worker.items[-1]["name"] == "exchange_holder" and rig.worker.items[-1]["args"] == [rig.ids[1]]
    assert rig.exchange_notes().read()["now"] == dict(rig.exchange_notes().read()["now"], back=rig.ids[3], to=rig.ids[1])  # Bar 3 goes back first
    with pytest.raises(Refused, match="Unknown"):
        run(rig.post("exchanger", dict(action="dance")))


def test_while_it_moves_nothing_else_moves_the_stages_and_the_server_says_why(rig):
    rig.now[0] = reading(state="returning", slot=3, step="Retrieve the Sample")
    rig.backend.state["queue"] = []
    state = run(rig.get("state", {}))
    assert state["idle"] is False and state["exchanging"] and "Bar 3 goes back" in state["idle_blocker"]
    for call in (lambda: rig.backend.controls.submit_named("mv", ["sample_piezo_x", 1]),
                 lambda: rig.refuse_direct_beam(), lambda: rig.post("exchanger", dict(action="return"))):
        with pytest.raises(Refused, match="Bar 3 goes back|moving"):
            run(call())
    assert not rig.worker.items
    for action in ("hold", "resume", "abort", "recover"):  # but the controls of the exchanger itself work
        run(rig.post("exchanger", dict(action=action)))
        assert rig.worker.functions[-1] == f"exchange_{action}"


def test_after_an_exchange_the_bar_of_the_place_is_the_one_on_the_stage(rig):
    run(rig.post("exchanger", dict(action="stage_ok", confirmed=True)))
    run(rig.post("exchanger", dict(action="load", holder_id=rig.ids[1])))
    rig.now[0] = reading(state="loading", slot=3)
    run(rig.get("exchanger-state", {}))
    assert rig.exchange_notes().read().get("now")
    rig.exchange_time = -float("inf")
    rig.now[0] = reading(state="idle", slot=1)
    run(rig.get("exchanger-state", {}))
    assert rig.samples().read()["mounted"] == rig.ids[1] and "now" not in rig.exchange_notes().read() and rig.samples().read()["homing"] is None
    run(rig.post("exchanger", dict(action="homed", done=False)))
    assert rig.samples().read()["homing"]["pending"]
    rig.exchange_notes().set_now(dict(back=rig.ids[1], only_return=True))
    rig.exchange_time = -float("inf")
    rig.now[0] = reading(state="idle", slot=0)  # it was returned: the stage is empty
    run(rig.get("exchanger-state", {}))
    assert rig.samples().read()["mounted"] is None and rig.samples().read()["homing"]["pending"]  # nothing was homed by returning a bar


def test_a_bar_is_given_a_place_and_a_place_holds_one_bar(rig):
    book = rig.samples()
    with pytest.raises(ValueError, match="Place 1 is kept for Bar 1"):
        book.edit(dict(op="bar_place", holder_id=rig.ids[2], place=1))
    book.edit(dict(op="bar_place", holder_id=rig.ids[1], place=None))
    book.edit(dict(op="bar_place", holder_id=rig.ids[2], place=1))
    assert {h["name"]: h["place"] for h in book.read()["holders"]} == {"Bar 1": None, "Bar 2": 1, "Bar 3": 3}
    for place in (0, 9):
        with pytest.raises(Exception):
            book.edit(dict(op="bar_place", holder_id=rig.ids[1], place=place))
    book.edit(dict(op="unmount", previous=rig.ids[3]))
    assert book.read()["mounted"] is None


def test_the_queue_refuses_a_bar_in_no_place_and_counts_three_minutes_for_each_exchange():
    from acquire.planner import Measurement
    names, known = {"a": "Bar A", "b": "Bar B", "c": "Bar C"}, dict(energy_now=16000.0)
    ask = Measurement(samples=[dict(id="1", holder_id="a", updated=1.0, name="s1"), dict(id="2", holder_id="b", updated=1.0, name="s2")], exposure=1.0, q="saxs")
    bars = dict(mounted="a", bars=names, exchange=True, **known)
    with pytest.raises(ValueError, match="Bar B is in no place of the sample exchanger"):
        measure_bars(ask, 1e4, places=dict(a=1, b=None), **bars)
    with pytest.raises(ValueError, match="Bar A is on the stage and has no place to go back to"):
        measure_bars(ask, 1e4, places=dict(a=None, b=2), **bars)
    plan = measure_bars(ask, 1e4, places=dict(a=1, b=2), **bars)
    plain = measure_bars(ask, 1e4, **dict(bars, exchange=False))
    assert plan["seconds"] - plain["seconds"] == planner.EXCHANGE_SECONDS == 180
    assert [i["name"] for i in plan["items"] if i["item_type"] == "plan" and i["name"] == "exchange_holder"] == ["exchange_holder"]
    assert planner.measure_bars(ask, 1e4, places=None, **bars)["items"]  # a worker that does not tell places is not blocked


def test_the_queue_table_names_the_bar_an_exchange_brings(rig):
    from acquire.describe import describe
    item = dict(item_type="plan", name="exchange_holder", args=[rig.ids[1]], item_uid="x")
    info = describe(item)
    assert info["exchange"] and info["seconds"] == 180 and info["holder_id"] == rig.ids[1]
    rig.backend.state.update(queue=[dict(item, **info)], history=[], running_item=None)
    rig.samples().read()
    rig.name_samples()
    assert rig.backend.state["queue"][0]["sample"] == "Bar 1"


def test_it_is_among_the_questions_of_add_and_start_but_blocks_nothing(rig):
    asks = run(rig.doubts([]))
    assert asks == []
    rig.now[0] = reading(safe=False, why_not="the stage is not at the exchange position")
    rig.exchange_time = -float("inf")
    asks = run(rig.doubts([]))
    assert asks == ["Not safe to run: the stage is not at the exchange position"]
    rig.now[0] = reading(slot=0)  # ready, only no bar: that is not a doubt
    run(rig.post("exchanger", dict(action="homed", done=False)))
    rig.exchange_time = -float("inf")
    assert any("not homed after a bar was loaded by hand" in a for a in run(rig.doubts([])))
    rig.now[0] = None  # no address known: nothing about the exchanger to ask or block; the homing question belongs to loading by hand
    rig.exchange_time = -float("inf")
    assert len(run(rig.doubts([]))) == 1 and run(rig.exchange_blocker()) == ""
    run(rig.post("exchanger", dict(action="homed", done=True)))
    assert run(rig.doubts([])) == []


def test_the_readings_are_turned_into_plain_values(monkeypatch):
    from acquire import addresses, readbacks
    table = {n: f"sim:{n}" for n in addresses.EXCHANGER}
    monkeypatch.setattr(addresses.BOOK, "table", {**(addresses.BOOK.table or {}), **table})
    raw = dict.fromkeys(addresses.EXCHANGER) | dict(exchanger_state="Loading", exchanger_step="Arm over the platform", exchanger_progress="42.0", exchanger_slot="0",
                                                    exchanger_gripper="3", exchanger_slot_1="Full", exchanger_slot_2="empty", exchanger_safe="No", exchanger_ready="1",
                                                    exchanger_control="On", exchanger_result="14 failed: grip lost", exchanger_why_not="stage not in place")
    monkeypatch.setattr(readbacks, "read_many", lambda pvs: raw)
    got = exchanger.read()
    assert (got["state"], got["progress"], got["slot"], got["gripper"], got["safe"], got["ready"], got["control"]) == ("loading", 42, 0, 3, False, True, True)
    assert (got["slots"][1], got["slots"][2], got["slots"][3]) == ("full", "empty", "unknown")
    assert got["result"] == dict(count="14", ok=False, reason="grip lost") and got["homed"] is None
    monkeypatch.setattr(addresses.BOOK, "table", {n: v for n, v in addresses.BOOK.table.items() if n != "exchanger_state"})
    assert exchanger.read() is None  # without the address the page says so to staff and users do not see it


def test_the_progress_of_the_next_exchange_starts_at_zero():
    book, notes, tracker = dict(holders=[], mounted=None), {}, Tracker()
    first = view(reading(state="loading", progress=97), book, notes, tracker=tracker, now=100)["exchange"]["progress"]
    assert first["fraction"] == 0.97
    view(reading(state="idle", progress=100), book, notes, tracker=tracker, now=110)
    assert view(reading(state="loading", progress=3), book, notes, tracker=tracker, now=200)["exchange"]["progress"]["fraction"] == 0.03


PUMPED = dict(chamber=dict(state="pumped"), shutters=dict(photon="closed", fast="closed"), scan=None)


def look(rig):
    rig.exchange_time = -float("inf")
    return run(rig.get("exchanger-state", {}))
def test_a_load_from_a_place_that_looks_empty_is_refused_and_a_shutter_is_closed_with_the_load(rig):
    run(rig.post("exchanger", dict(action="stage_ok", confirmed=True)))
    rig.now[0] = reading(slots={**reading()["slots"], 1: "empty"})
    rig.exchange_time = -float("inf")
    with pytest.raises(Refused, match="place 1 is empty"):
        run(rig.post("exchanger", dict(action="load", holder_id=rig.ids[1])))
    assert not rig.worker.items
    rig.now[0] = reading()
    rig.exchange_time = -float("inf")
    rig.beamline_state = AsyncMock(return_value=dict(PUMPED, shutters=dict(photon="open", fast="closed")))
    with pytest.raises(Refused, match="photon shutter must be closed first"):
        run(rig.post("exchanger", dict(action="load", holder_id=rig.ids[1])))
    page = look(rig)
    assert page["shutter_only"] and page["shutter"] == "open"  # one confirmation: close it, then load
    run(rig.post("exchanger", dict(action="load", holder_id=rig.ids[1], close_shutter=True)))
    assert "shutter_close_now" in rig.worker.functions and rig.worker.items[-1]["name"] == "exchange_holder"
    rig.beamline_state = AsyncMock(return_value=dict(PUMPED, shutters=dict(photon="closed", fast="open")))
    assert not look(rig)["shutter_only"]  # a held fast shutter is not closed for you


def test_the_confirmation_about_the_stage_waits_for_the_pump_and_says_why(rig):
    rig.beamline_state = AsyncMock(return_value=dict(PUMPED, chamber=dict(state="vented")))
    with pytest.raises(Refused, match="vented.*voids"):
        run(rig.post("exchanger", dict(action="stage_ok", confirmed=True)))
    assert not rig.exchange_notes().read().get("stage")
    rig.beamline_state = AsyncMock(return_value=dict(PUMPED, chamber=dict(state="pumping")))
    run(rig.post("exchanger", dict(action="stage_ok", confirmed=True)))
    assert exchanger.stage_confirmed(rig.exchange_notes().read())
    notes = Notes(MemoryRedis())  # the closed chamber, pumping, no longer voids the answer
    notes.watch_chamber("vented")
    notes.watch_chamber("pumping")
    notes.confirm_stage("Ann")
    assert exchanger.stage_confirmed(notes.read())


def test_after_a_fault_it_says_what_happened_where_the_bar_is_what_is_safe_and_what_the_queue_does(rig):
    run(rig.post("exchanger", dict(action="stage_ok", confirmed=True)))
    run(rig.post("exchanger", dict(action="load", holder_id=rig.ids[1])))
    rig.backend.state["queue"] = [dict(name="load_sample", data=True), dict(name="acquire_from_spec", data=True)]
    rig.beamline_state = AsyncMock(return_value=dict(PUMPED, chamber=dict(state="vented")))
    rig.now[0] = reading(state="fault", step="Home the Smaracts", slot=0, gripper=1, result=dict(count="13", ok=False, reason="vacuum lost"))
    fault = look(rig)["exchange"]
    assert [line["label"] for line in fault["report"]] == ["What happened", "Where the bar is", "Vacuum, detectors, shutter", "The queue"]
    happened, where, vacuum, queue = (line["text"] for line in fault["report"])
    assert happened == "Vacuum lost. It was: homing the stage motors."
    assert "Bar 1 is in the gripper" in where and "The stage is empty" in where
    assert vacuum == "The chamber is vented: keep the detectors off. The photon shutter is closed."
    assert "2 scans wait and none starts by itself" in queue and "The exchange to Bar 1 was cut off" in queue
    assert "Ask beamline staff" in fault["may"]["user"] and "Recover" in fault["may"]["staff"]
    rig.now[0] = reading(state="fault", slot=0, gripper=0, result=dict(count="13", ok=False, reason="no bar was gripped in place 1"))
    rig.exchange_time = -float("inf")
    nothing = look(rig)["exchange"]["report"][1]["text"]
    assert nothing.startswith("Nothing was found in the place of Bar 1. Bar 1: not known, staff must look")  # the sensor of the place may be wrong


def test_the_exchange_that_was_cut_off_is_offered_again_and_goes_in_front_of_the_waiting_scans(rig):
    run(rig.post("exchanger", dict(action="stage_ok", confirmed=True)))
    run(rig.post("exchanger", dict(action="load", holder_id=rig.ids[1])))
    rig.now[0] = reading(state="fault", slot=0, gripper=None, result=dict(count="13", ok=False, reason="grip lost"))
    look(rig)
    assert rig.exchange_notes().read()["interrupted"]["to"] == rig.ids[1]
    rig.backend.state["queue"] = [dict(name="load_sample", data=True), dict(name="acquire_from_spec", data=True)]
    rig.now[0] = reading(state="idle", slot=0, gripper=None)  # recovered, but nobody knows whether the gripper holds a bar
    offer = look(rig)["resume"]
    assert offer["text"] == "Go on with the night: load Bar 1, then the 2 waiting scans" and offer["waiting"] == 2
    with pytest.raises(Refused, match="gripper"):
        run(rig.post("exchanger", dict(action="go_on")))
    rig.now[0] = reading(state="idle", slot=0, gripper=0)
    rig.backend.get = AsyncMock(return_value=dict(items=[dict(name="load_sample", args=[rig.ids[2], "x"])]))
    rig.backend.read = AsyncMock(return_value=dict(plan_queue_uid="q1"))
    rig.backend.queue_controls = SimpleNamespace(run=AsyncMock())
    rig.add_batch = AsyncMock()
    with pytest.raises(Refused, match="next waiting scans are on Bar 2, not on Bar 1"):  # never measured under the wrong bar
        run(rig.post("exchanger", dict(action="go_on")))
    assert not rig.add_batch.await_count
    rig.backend.get = AsyncMock(return_value=dict(items=[dict(name="load_sample", args=[rig.ids[1], "x"])]))
    run(rig.post("exchanger", dict(action="go_on")))
    added = rig.add_batch.await_args.args[0]
    assert added["pos"] == "front" and added["items"] == [dict(item_type="plan", name="exchange_holder", args=[rig.ids[1]])]
    rig.backend.queue_controls.run.assert_awaited_with("start", "q1")
    rig.backend.get = AsyncMock(return_value=dict(items=[dict(name="exchange_holder", args=[rig.ids[1]]), dict(name="load_sample", args=[rig.ids[1], "x"])]))
    rig.add_batch.reset_mock()
    run(rig.post("exchanger", dict(action="go_on")))  # it is in front already: nothing is added twice
    assert not rig.add_batch.await_count
    rig.exchange_notes().set_now(None)
    rig.now[0] = reading(state="idle", slot=1)  # the bar is there after all: nothing is offered any more
    rig.exchange_time = -float("inf")
    assert "resume" not in look(rig) and "interrupted" not in rig.exchange_notes().read()
    run(rig.post("exchanger", dict(action="forget")))


def test_pause_and_stop_of_the_queue_do_not_pretend_to_hold_the_arm(rig):
    rig.backend.queue_controls = SimpleNamespace(run=AsyncMock())
    rig.now[0] = reading(state="loading", slot=3, step="Pickup the Sample")
    for action in ("pause-deferred", "pause-immediate", "stop-plan", "abort-plan"):
        with pytest.raises(Refused, match="do not act on the arm"):
            run(rig.post("queue-action", dict(action=action, expected="x")))
    assert not rig.backend.queue_controls.run.await_count
    rig.now[0] = reading(state="fault", slot=0, gripper=None)  # stopped: nothing moves, so the queue may be stopped
    rig.exchange_time = -float("inf")
    run(rig.post("queue-action", dict(action="stop-plan", expected="x")))


def test_every_state_gives_a_whole_view_for_the_page_even_when_the_notes_cannot_be_read(rig):
    run(rig.post("exchanger", dict(action="stage_ok", confirmed=True)))
    for state in ("idle", "loading", "returning", "held", "aborted", "fault", "stowed", None):
        for slot in (None, 0, 1, 3, 5):
            for gripper in (None, 0, 1):
                for result in (None, dict(count="1", ok=True, reason=""), dict(count="2", ok=False, reason="grip lost")):
                    for status in (PUMPED, dict(PUMPED, chamber=dict(state="vented")), {}):
                        rig.beamline_state = AsyncMock(return_value=status)
                        rig.now[0] = reading(state=state, slot=slot, gripper=gripper, result=result)
                        rig.exchange_time = -float("inf")
                        page = look(rig)
                        assert "problem" not in page, (state, slot, gripper, result, page.get("problem"))
                        assert len(page["places"]) == 8 and page["on_stage"]["text"] and page["safe"]["text"] and "why_not_load" in page
                        assert page["safe"]["ok"] == (page["safe"]["level"] == "ok")
                        if state in ("aborted", "fault", "held"):
                            assert len(page["exchange"]["report"]) == 4 and page["exchange"]["may"]["user"]
    rig.samples = lambda: (_ for _ in ()).throw(RuntimeError("redis is gone"))
    rig.exchange_time = -float("inf")
    broken = run(rig.exchange_view())
    assert broken["configured"] and "redis is gone" in broken["problem"] and len(broken["places"]) == 8 and not broken["safe"]["ok"] and broken["on_stage"]["text"]
