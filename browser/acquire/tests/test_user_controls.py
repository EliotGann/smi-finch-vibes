import asyncio
from types import SimpleNamespace

import pytest

from acquire import user_controls
from acquire.commissioning import Commissioning, Refused, Rejected
from acquire.queue_controls import QueueControls
from acquire.user_controls import UserControls

SCAN = dict(manager_state="executing_queue", re_state="running", worker_environment_state="executing_plan",
            worker_environment_exists=True, running_item_uid="scan")
IDLE = dict(manager_state="idle", re_state="idle", worker_environment_state="idle",
            worker_environment_exists=True, running_item_uid=None)
PLANS = ("startWAXS", "start_pump", "start_vent", "linkam_set", "linkam_off", "lakeshore_set", "lakeshore_off", "camera_snapshot")


class Worker:
    """Pauses, stops and runs functions as asked; records everything in order."""

    def __init__(self, status=IDLE, *, stubborn=False, failing=None):
        self.status, self.stubborn, self.failing = dict(status), stubborn, failing
        self.log, self.batches, self.functions, self.offline = [], [], [], 0

    async def get(self, path, body=None):
        if path == "status":
            if self.offline:
                self.offline -= 1
                raise OSError("offline")
            return dict(self.status)
        if path == "task/result":
            name = body["task_uid"]
            ok = name != self.failing
            return dict(status="completed", result=dict(success=ok, msg="" if ok else "it did not move", return_value="x"))
        return {"plans/allowed": {"plans_allowed": dict.fromkeys(PLANS, {})}, "devices/allowed": {"devices_allowed": {}}}[path]

    async def post(self, path, body):
        self.log.append(path)
        if path == "function/execute":
            self.log[-1] = body["item"]["name"]
            self.functions.append(body)
            return {"task_uid": body["item"]["name"]}
        if path == "queue/item/add/batch":
            self.batches.append(body)
        if path == "re/pause" and self.stubborn:
            raise Rejected("cannot pause")
        if path == "re/pause" and body["option"] == "immediate":
            self.status.update(manager_state="paused", re_state="paused")
        if path == "re/stop":
            self.status = dict(IDLE)
        return {"success": True}


def rig(worker):
    async def immediate(item):
        worker.log.append((item["name"], item["args"]))
        return {"item": {"item_uid": "u"}}
    controls = Commissioning(worker.get, immediate)
    backend = SimpleNamespace(controls=controls, queue_controls=QueueControls(worker.get, worker.post, controls))
    return UserControls(backend, worker.get, worker.post)


def run(work):
    return asyncio.run(work)


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    sleep = asyncio.sleep
    monkeypatch.setattr(user_controls.asyncio, "sleep", lambda s: sleep(0))


def test_shutter_when_idle():
    worker = Worker()
    ui = rig(worker)
    run(ui.shutter({"action": "open"}))
    run(ui.shutter({"action": "close"}))
    assert worker.log == ["shutter_open_now", "shutter_close_now"]
    assert all(f["run_in_background"] for f in worker.functions)


def test_close_now_stops_the_scan_first():
    worker = Worker(SCAN)
    assert "Scan stopped" in run(rig(worker).shutter(dict(action="close", when="now", expected="scan")))["message"]
    assert worker.log == ["re/pause", "re/stop", "shutter_close_now"]


@pytest.mark.parametrize("worker, expected", [(Worker(SCAN, stubborn=True), "scan"), (Worker(SCAN), "older scan")])
def test_close_now_closes_even_if_the_scan_cannot_be_stopped(worker, expected):
    reply = run(rig(worker).shutter(dict(action="close", when="now", expected=expected)))
    assert worker.log[-1] == "shutter_close_now" and "not stopped" in reply["message"]


@pytest.mark.parametrize("then, says", [
    (dict(manager_state="paused", re_state="paused"), "scan is paused"), (IDLE, "had finished")])
def test_close_after_the_step_waits_and_survives_lost_replies(then, says):
    async def scenario():
        worker = Worker(SCAN)
        ui = rig(worker)
        await ui.shutter(dict(action="close", when="after", expected="scan"))
        for _ in range(20):
            await asyncio.sleep(0)
        assert worker.log == ["re/pause"] and ui.state["closing"]
        with pytest.raises(Refused):
            await ui.shutter({"action": "open"})
        worker.offline = 3
        worker.status.update(then)
        await ui.closing
        assert worker.log == ["re/pause", "shutter_close_now"] and says in ui.message
    run(scenario())


def test_a_shutter_that_stays_open_is_reported():
    worker = Worker(failing="shutter_close_now")
    ui = rig(worker)
    with pytest.raises(Refused, match="did not move"):
        run(ui.shutter({"action": "close"}))
    assert ui.message == "it did not move"

    async def later():
        worker = Worker(SCAN, failing="shutter_close_now")
        ui = rig(worker)
        await ui.shutter(dict(action="close", when="after", expected="scan"))
        worker.status = dict(IDLE)
        await ui.closing
        assert "MAY STILL BE OPEN" in ui.message
    run(later())


@pytest.mark.parametrize("action", ["pump", "vent"])
def test_chamber_now_and_in_the_queue(action):
    worker = Worker()
    ui = rig(worker)
    run(ui.chamber({"action": action}))
    assert worker.log == [(f"start_{action}", [])]
    run(ui.chamber({"action": action, "queue": True}))
    assert worker.batches == [{"pos": "back", "items": [
        {"item_type": "plan", "name": f"start_{action}"}, {"item_type": "instruction", "name": "queue_stop"}]}]


def test_the_waxs_detector_is_started_again_but_not_during_a_scan():
    worker = Worker()
    run(rig(worker).chamber({"action": "start_waxs"}))
    assert worker.log == [("startWAXS", [])]
    worker = Worker(SCAN)
    with pytest.raises(Refused):
        run(rig(worker).chamber({"action": "start_waxs"}))
    assert not worker.log


def test_no_vent_now_during_a_scan():
    worker = Worker(SCAN)
    with pytest.raises(Refused):
        run(rig(worker).chamber({"action": "vent"}))
    assert not worker.log


def test_proposal_switch_runs_the_profile_function_and_shows_its_refusal():
    worker = Worker()
    ui = rig(worker)
    for number in ("", "abc", "12 34", None, "pass-"):
        with pytest.raises(Refused):
            run(ui.proposal({"number": number}))
    assert not worker.functions
    run(ui.proposal({"number": " pass-123456 "}))
    assert worker.functions[-1] == {"item": {"item_type": "function", "name": "proposal_swap",
                                             "kwargs": {"proposal_id": "123456"}}, "run_in_background": False}
    with pytest.raises(Refused, match="it did not move"):
        run(rig(Worker(failing="proposal_swap")).proposal({"number": "1"}))


def test_linkam_and_project():
    worker = Worker()
    ui = rig(worker)
    for body in ({}, dict(temperature=80, rate=0), dict(temperature=float("nan"), rate=5), dict(temperature="80", rate=5)):
        with pytest.raises(Refused):
            run(ui.linkam(body))
    run(ui.linkam(dict(temperature=80, rate=5, queue=True)))
    assert worker.batches[0]["items"] == [{"item_type": "plan", "name": "linkam_set", "args": [80, 5]}]
    run(ui.linkam(dict(temperature=80, rate=5)))
    assert worker.log[-1] == ("linkam_set", [80, 5])
    for name in ("", "  ", "x" * 101, "a\nb", None):
        with pytest.raises(Refused):
            run(ui.project({"name": name}))
    run(ui.project({"name": " films "}))
    assert worker.functions[-1] == {"item": {"item_type": "function", "name": "project_set",
                                             "kwargs": {"project_name": "films"}}, "run_in_background": False}


def test_direct_beam_needs_a_confirmation_and_closing_does_not():
    worker = Worker()
    ui = rig(worker)
    with pytest.raises(Refused, match="YAG"):
        run(ui.direct_beam({"action": "open"}))
    assert worker.functions == []
    for action in ("open", "renew", "close"):
        run(ui.direct_beam({"action": action, "confirmed": True}))
    assert [f["item"]["name"] for f in worker.functions] == ["direct_beam_open", "direct_beam_renew", "direct_beam_close"]
    assert worker.functions[0]["item"]["kwargs"] == dict(confirmed=True, by="finch") and all(f["run_in_background"] for f in worker.functions)


def test_nothing_starts_while_the_fast_shutter_is_held_open():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from acquire.service import Acquisition

    mode = dict(active=True, until=1)
    app = Acquisition(SimpleNamespace(controls=SimpleNamespace(), queue_controls=SimpleNamespace(run=AsyncMock(return_value="ok")), read=AsyncMock()), {})
    app.store = SimpleNamespace(read=lambda db, *keys: [mode])
    app.controls = SimpleNamespace(direct_beam=AsyncMock(return_value={"message": "closed"}))
    for body in ({"action": "start", "expected": "q"}, {"action": "resume", "expected": "any"}):
        with pytest.raises(Refused, match="held open by hand"):
            run(app.post("queue-action", body))
    with pytest.raises(Refused, match="held open by hand"):
        run(app.goto(None, 1))
    run(app.post("queue-action", {"action": "stop-plan", "expected": "any"}))
    run(app.post("direct-beam", {"action": "leave"}))
    assert app.controls.direct_beam.await_args.args[0] == {"action": "close"}
    mode["active"] = False
    app.controls.direct_beam.reset_mock()
    run(app.post("direct-beam", {"action": "leave"}))
    run(app.post("queue-action", {"action": "start", "expected": "q"}))
    app.controls.direct_beam.assert_not_awaited()


def test_without_redis_nothing_starts_and_leaving_staff_tools_still_closes():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock
    from acquire.beamline_status import StatusStore
    from acquire.service import Acquisition

    app = Acquisition(SimpleNamespace(controls=SimpleNamespace(), queue_controls=SimpleNamespace(run=AsyncMock()), read=AsyncMock()), {})
    app.store = StatusStore(Mock(side_effect=ConnectionError))
    app.controls = SimpleNamespace(direct_beam=AsyncMock(return_value={"message": "closed"}))
    with pytest.raises(Refused, match="not known whether"):
        run(app.post("queue-action", {"action": "start", "expected": "q"}))
    run(app.post("direct-beam", {"action": "leave"}))
    assert app.controls.direct_beam.await_args.args[0] == {"action": "close"}


def test_lakeshore_and_go():
    worker = Worker()
    ui = rig(worker)
    for body in ({}, dict(temperature=700), dict(temperature="60")):
        with pytest.raises(Refused):
            run(ui.lakeshore(body))
    run(ui.lakeshore(dict(temperature=80)))
    assert worker.log[-1] == ("lakeshore_set", [80])
    ui = rig(worker)
    run(ui.lakeshore(dict(off=True)))
    assert worker.log[-1] == ("lakeshore_off", [])
    run(ui.go({}))
    assert "go_now" in str(worker.log[-1])
