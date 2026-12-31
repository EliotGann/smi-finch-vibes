import asyncio
from unittest.mock import AsyncMock

import pytest

from acquire.commissioning import Refused
from acquire.queue_controls import available
from simulator import Simulator


def test_queue_stop_finishes_current_without_starting_next():
    async def scenario():
        sim = Simulator()
        now = [0.0]
        sim.demo.clock = lambda: now[0]
        run = sim.queue_controls.run
        await run("start", sim.state["queue_revision"])
        running = sim.state["running_uid"]
        await run("stop-after", running)
        assert sim.state["stop_pending"] and sim.state["re"] == "running"
        await run("cancel-stop", running)
        assert not sim.state["stop_pending"]
        await run("stop-after", running)
        now[0] += 16
        assert sim.state["manager"] == "idle" and sim.state["count"] == 1
        assert sim.state["history"][0]["uid"] == running

    asyncio.run(scenario())


@pytest.mark.parametrize("pause", ["pause-deferred", "pause-immediate"])
def test_pause_resume_preserves_item_and_queue(pause):
    async def scenario():
        sim = Simulator()
        run = sim.queue_controls.run
        await run("start", sim.state["queue_revision"])
        uid = sim.state["running_uid"]
        await run(pause, uid)
        assert sim.state["re"] == "paused" and sim.state["queue_actions"][0] == "resume"
        with pytest.raises(Refused):
            await run("resume", "a-different-plan")
        await run("resume", uid)
        assert sim.state["running_uid"] == uid and sim.state["re"] == "running"
        assert sim.state["count"] == 1 and not sim.state["history"]

    asyncio.run(scenario())


def test_reload_waits_for_close_and_preserves_queue():
    async def scenario():
        sim = Simulator()
        before = list(sim.state["queue"])
        await sim.queue_controls.run("reload", sim.state["queue_revision"])
        assert sim.state["idle"] and sim.state["queue"] == before
        assert list(sim.log)[-3:] == [
            "Simulator accepted environment/close",
            "Simulator accepted permissions/reload",
            "Simulator accepted environment/open",
        ]

    asyncio.run(scenario())


def test_reload_names_new_plans_and_reports_refused_permissions():
    async def scenario():
        sim = Simulator()
        sim.controls.caps = {"plans": ["mv"]}
        await sim.queue_controls.run("reload", sim.state["queue_revision"])
        assert "New: mvr." in sim.queue_controls.message and "NOT" not in sim.queue_controls.message
        sim.demo.deny_permissions = True
        await sim.queue_controls.run("reload", sim.state["queue_revision"])
        assert sim.state["idle"] and "NOT reloaded" in sim.queue_controls.message

    asyncio.run(scenario())


def test_reload_waits_for_the_chamber():
    async def scenario():
        sim = Simulator()
        sim.controls.chamber_active = AsyncMock(return_value=True)
        with pytest.raises(Refused, match="chamber"):
            await sim.queue_controls.run("reload", sim.state["queue_revision"])
        assert sim.state["idle"] and len(sim.log) == 1

    asyncio.run(scenario())


def test_reload_refuses_busy_autostart_and_stale_queue():
    async def scenario():
        sim = Simulator()
        s = await sim.get("status")
        assert "reload" not in available(dict(s, queue_autostart_enabled=True))
        with pytest.raises(Refused):
            await sim.queue_controls.run("start", "stale")
        await sim.queue_controls.run("start", sim.state["queue_revision"])
        with pytest.raises(Refused):
            await sim.queue_controls.run("reload", sim.state["queue_revision"])
        assert sim.state["running_uid"] and sim.demo.open

    asyncio.run(scenario())


def test_reload_does_not_open_or_retry_after_lost_close_ack():
    async def scenario():
        sim = Simulator()
        control = sim.queue_controls
        control.post = AsyncMock(side_effect=TimeoutError())
        with pytest.raises(TimeoutError):
            await control.run("reload", sim.state["queue_revision"])
        control.post.assert_awaited_once_with("environment/close", {})
        assert "unknown" in control.message

    asyncio.run(scenario())


def test_stop_works_on_whatever_runs_now():
    """The scan often changes between reading the screen and pressing Stop."""
    import asyncio
    from types import SimpleNamespace
    from acquire.queue_controls import QueueControls

    status = dict(worker_environment_exists=True, manager_state="executing_queue", re_state="running", running_item_uid="second", plan_queue_uid="q")
    sent = []

    async def get(_):
        return dict(status)

    async def post(path, body):
        sent.append(path)
        if path == "re/pause":
            status.update(manager_state="paused", re_state="paused", running_item_uid="third")

    async def go(action, expected):
        return await QueueControls(get, post, SimpleNamespace(lock=asyncio.Lock(), pending=None)).run(action, expected)

    with pytest.raises(Refused):
        asyncio.run(go("stop-plan", "first"))
    assert "stopped" in asyncio.run(go("stop-plan", "any")) and sent == ["re/pause", "re/stop"]
    status.update(manager_state="idle", re_state="idle", running_item_uid=None, items_in_queue=1)
    with pytest.raises(Refused):  # starting still needs the queue that was shown
        asyncio.run(go("start", "any"))


def test_starting_can_open_and_close_the_shutter():
    from types import SimpleNamespace
    from acquire.queue_controls import QueueControls

    status = dict(worker_environment_exists=True, manager_state="idle", re_state="idle", worker_environment_state="idle", items_in_queue=1, plan_queue_uid="q")
    sent = []

    async def post(path, body):
        sent.append((path, (body.get("item") or {}).get("name"), body.get("pos")))

    async def go(shutter, action="start"):
        sent.clear()
        await QueueControls(AsyncMock(return_value=status), post, SimpleNamespace(lock=asyncio.Lock(), pending=None)).run(action, "q", shutter)
        return sent

    start = ("queue/start", None, None)
    assert asyncio.run(go(None)) == [start]
    assert asyncio.run(go("open")) == [("queue/item/add", "shopen", "front"), start]
    assert asyncio.run(go("both")) == [("queue/item/add", "shopen", "front"), ("queue/item/add", "shclose", "back"), start]
    for bad in (("maybe", "start"), ("open", "resume")):
        with pytest.raises(Refused):
            asyncio.run(go(*bad))


def test_a_start_that_is_refused_leaves_no_shutter_steps_behind():
    from types import SimpleNamespace
    from acquire.commissioning import Rejected
    from acquire.queue_controls import QueueControls

    status = dict(worker_environment_exists=True, manager_state="idle", re_state="idle", worker_environment_state="idle", items_in_queue=1, plan_queue_uid="q")
    sent = []

    async def post(path, body):
        sent.append((path, body))
        if path == "queue/start":
            raise Rejected("locked")
        return {"item": {"item_uid": f"u{len(sent)}"}}
    with pytest.raises(Rejected):
        asyncio.run(QueueControls(AsyncMock(return_value=status), post, SimpleNamespace(lock=asyncio.Lock(), pending=None)).run("start", "q", "both"))
    assert sent[-1] == ("queue/item/remove/batch", {"uids": ["u1", "u2"], "ignore_missing": True})


SCAN = dict(item_type="plan", name="acquire_from_spec", args=[dict(name="B4-3", md=dict(sample_id="s3"), geometry="reflection", axes=[])])
LOAD = dict(item_type="plan", name="load_sample", args=["bar4", "s3", "t", 2000.0, "pass-1"], item_uid="l")


def queue(status, waiting=(), running=None, history=()):
    from types import SimpleNamespace
    from acquire.queue_controls import QueueControls
    sent = []
    replies = {"status": status, "queue/get": dict(items=list(waiting), running_item=running or {}), "history/get": dict(items=list(history))}

    async def get(path):
        return dict(replies[path])

    async def post(path, body):
        sent.append((path, (body or {}).get("item")))
        if path == "re/pause":
            status.update(manager_state="paused", re_state="paused")
    return QueueControls(get, post, SimpleNamespace(lock=asyncio.Lock(), pending=None)), sent


@pytest.mark.parametrize("item, ending", [(SCAN, "re/stop"), (LOAD, "re/abort"), (dict(name="move_stages", args=[dict(piezo_x=1)]), "re/abort"),
                                          (dict(name="align_sample", args=["bar4", "s3", "t", 2000.0, "gi", 0.1]), "re/abort")])
def test_stop_now_never_drops_the_step_before_a_scan(item, ending):
    """A stopped step counts as done: the scan after a cut move was measured at the sample before, under the right name."""
    controls, sent = queue(dict(worker_environment_exists=True, manager_state="executing_queue", re_state="running", running_item_uid="u"), running=item)
    message = asyncio.run(controls.run("stop-plan", "u"))
    assert [path for path, _ in sent] == ["re/pause", ending] and ("back at the front" in message) == (ending == "re/abort")


def test_a_start_goes_to_the_sample_of_the_first_scan():
    idle = dict(worker_environment_exists=True, manager_state="idle", re_state="idle", worker_environment_state="idle", items_in_queue=1, plan_queue_uid="q")

    def started(waiting, history, shutter=None):
        controls, sent = queue(dict(idle), waiting, history=history)
        asyncio.run(controls.run("start", "q", shutter))
        return [item and item["name"] for _, item in sent], sent
    done, cut = dict(result=dict(exit_status="completed")), dict(result=dict(exit_status="stopped"))
    names, sent = started([SCAN], [dict(LOAD, **done)])  # it stopped after the move, and somebody may have moved the stage since
    assert names == ["load_sample", None] and sent[0][1] == dict(item_type="plan", name="load_sample", args=LOAD["args"])
    aligned = dict(item_type="plan", name="align_sample", args=["bar4", "s3", "t", 2000.0, "gi", 0.1, "", True], **done)
    assert started([SCAN], [aligned])[1][0][1]["args"] == ["bar4", "s3", "t", 2000.0]
    energy = dict(item_type="plan", name="move_energy", args=[16100], **cut)
    assert started([SCAN], [dict(LOAD, **done), energy])[0] == ["load_sample", "move_energy", None]
    assert started([SCAN], [dict(LOAD, **done), dict(energy, meta=dict(smi_acquire_command="x"))])[0] == ["load_sample", None]  # a move by hand
    assert started([SCAN], [dict(LOAD, **done)], "open")[0] == ["load_sample", "shopen", None]  # each goes to the front
    assert started([LOAD, SCAN], [dict(LOAD, **cut)])[0] == [None]  # it goes there anyway
    assert started([SCAN], [])[0] == [None]

    async def refresh(steps):
        return [dict(s, args=[*s["args"][:2], "new", *s["args"][3:]]) for s in steps]
    controls, sent = queue(dict(idle), [SCAN], history=[dict(LOAD, **done)])
    controls.refresh = refresh
    asyncio.run(controls.run("start", "q"))
    assert sent[0][1]["args"][2] == "new"  # the position was corrected in between
