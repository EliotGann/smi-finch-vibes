import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from acquire import alignment
from acquire.commissioning import Commissioning, Refused

IDLE = dict(manager_state="idle", re_state="idle", worker_environment_exists=True, worker_environment_state="idle",
            plan_queue_mode={"ignore_failures": False})
NAMES = ("sample_piezo_x", "sample_piezo_y", "sample_piezo_th", "stage_x", "stage_theta", "cslit.h", "cslit.vg", "hfm.x", "piezo.x", "waxs", "energy",
         "oav_acquire_time")
SEEN = ("pil2M", "pil900KW", "pin_diode", "xbpm2", "xbpm3")
PLANS = ("mv", "mvr", "move_slit", "scan", "rel_scan")
EDGE = dict(version=1, updated="2026-12-30T21:00:00Z", uid="u1", scan_id=7, sample_name="alignment", result=dict(
    motor="piezo_y", detector="pin_diode", profile_kind="edge", model_name="erf", fit_success=True, cen=40.0, peak=70.0, com=float("nan"),
    x=[-100.0 + 10 * i for i in range(21)], y=[float(i) for i in range(21)], yerr=[1.0] * 21, left_base=None))


def acquire(status=IDLE, published=None, direct=None, pose=None):
    tree = {n: {"is_movable": True} for n in NAMES} | {n: {"is_movable": False} for n in SEEN}
    replies = {"plans/allowed": {"plans_allowed": dict.fromkeys(PLANS, {})}, "devices/allowed": {"devices_allowed": tree}, "status": status}
    ctl = Commissioning(AsyncMock(side_effect=replies.__getitem__), AsyncMock(return_value={"item": {"item_uid": "receipt"}}),
                        exposure="oav_acquire_time", piezo_jogs=True, huber_jogs=True)
    stored = {alignment.DIRECT_BEAM_KEY: direct, alignment.RESULT_KEYS[0]: published}
    batch = AsyncMock()
    return SimpleNamespace(
        backend=SimpleNamespace(controls=ctl, read=AsyncMock(return_value=status)), add_batch=batch, enqueue=lambda items: batch({"items": items}),
        store=SimpleNamespace(read=lambda db, *keys: [stored.get(k) for k in keys]),
        current_pose=AsyncMock(return_value=pose or dict(piezo_x=0.0, piezo_y=0.0, piezo_th=0.0, stage_x=0.5, stage_theta=0.1)))


def post(acq, resource, body):
    return asyncio.run(getattr(alignment, resource)(acq, body))


def scan(**more):
    return dict(device="sample_piezo_y", detector="pin_diode", mode="rel", width=200, points=21) | more


def test_users_see_the_stages_and_staff_the_slits_first_then_the_rest():
    caps = asyncio.run(acquire().backend.controls.discover())
    found = alignment.motors(caps)
    assert [(m["device"], m["group"], m["user"]) for m in found if m["user"]][:2] == [("sample_piezo_x", "piezo", True), ("sample_piezo_y", "piezo", True)]
    assert {m["device"]: m["group"] for m in found if not m["user"]} == {"cslit.h": "slit", "cslit.vg": "slit", "hfm.x": "mirror"}
    assert "piezo.x" not in {m["device"] for m in found} and "waxs" not in {m["device"] for m in found}


def test_a_relative_scan_goes_through_the_same_plan_as_a_quick_scan():
    acq = acquire()
    post(acq, "scan", dict(scan=scan()))
    item = acq.add_batch.await_args.args[0]["items"][0]
    assert (item["name"], item["args"]) == ("rel_scan", [["pin_diode"], "sample_piezo_y", -100, 100])
    assert item["kwargs"] == dict(num=21, md=dict(sample_name="alignment", purpose="alignment"))
    post(acq, "scan", dict(scan=scan(mode="abs", start=-20, stop=60, name=" edge ")))
    item = acq.add_batch.await_args.args[0]["items"][0]
    assert (item["name"], item["args"]) == ("scan", [["pin_diode"], "sample_piezo_y", -20, 60]) and item["kwargs"]["md"]["sample_name"] == "edge"


def test_a_scan_runs_at_once_only_when_the_queue_is_idle():
    acq = acquire()
    sent = acq.backend.controls.submit_named = AsyncMock(return_value=dict(state="accepted"))
    post(acq, "scan", dict(now=True, scan=scan(detector="xbpm2")))
    assert sent.await_args.args[0] == "rel_scan" and sent.await_args.args[1][0] == ["xbpm2"]
    busy = acquire(dict(IDLE, re_state="running", manager_state="executing_queue"))
    with pytest.raises(Refused):
        post(busy, "scan", dict(now=True, scan=scan()))


@pytest.mark.parametrize("change, staff, text", [
    (dict(device="cslit.h"), False, "staff tools"),
    (dict(device="piezo.x"), True, "does not offer"),
    (dict(device="stage_x", mode="abs", start=0, stop=1), True, "around where it is"),
    (dict(width=30000), False, "wide"),
    (dict(mode="abs", start=0, stop=20000), False, "At most"),
    (dict(mode="abs", start=5, stop=5), False, "same"),
    (dict(detector=""), False, "Choose"),
])
def test_scans_the_worker_or_the_user_may_not_make_are_refused(change, staff, text):
    acq = acquire()
    with pytest.raises(Refused, match=text):
        post(acq, "scan", dict(staff=staff, scan=scan(**change)))
    acq.add_batch.assert_not_awaited()


def test_staff_may_scan_a_slit_and_the_detectors_wait_for_the_direct_beam():
    acq = acquire()
    post(acq, "scan", dict(staff=True, scan=scan(device="cslit.h", width=0.5)))
    assert acq.add_batch.await_args.args[0]["items"][0]["args"][1] == "cslit.h"
    caps = asyncio.run(acq.backend.controls.discover())
    shown = {d["key"]: d["why"] for d in alignment.detectors(caps, True)}
    assert shown["saxs"] == shown["waxs"] == "Not while the direct beam is on" and shown["pin_diode"] == ""
    caps["devices"].remove("xbpm3")
    assert {d["key"]: d["why"] for d in alignment.detectors(caps, False)}["xbpm3"] == "The worker does not offer it"
    with pytest.raises(Refused, match="direct beam"):
        post(acquire(direct=dict(active=True)), "scan", dict(scan=scan(detector="saxs")))
    post(acquire(direct=dict(active=False)), "scan", dict(scan=scan(detector="pin_diode")))


def test_the_newest_analysis_is_shown_and_none_is_said():
    assert alignment.newest([None, {}]) is None
    live = dict(EDGE, updated="2026-12-30T21:05:00Z", uid="u2", live=True, final=False, num_points=8)
    shown = alignment.newest([EDGE, live])
    assert shown["uid"] == "u2" and shown["live"] and shown["points"] == 8
    done = alignment.newest([EDGE])
    assert (done["kind"], done["cen"], done["com"], done["left_base"]) == ("edge", 40.0, None, None) and len(done["x"]) == 21 and not done["live"]


def test_a_move_goes_to_the_position_of_the_analysis_the_user_looked_at():
    acq = acquire(published=EDGE)
    sent = acq.backend.controls.submit_named = AsyncMock(return_value={})
    post(acq, "move", dict(device="sample_piezo_y", value=40.0, uid="u1"))
    assert sent.await_args.args[:2] == ("mv", ["sample_piezo_y", 40.0])
    for body, text in [(dict(uid="old"), "newer"), (dict(value=400.0), "outside"), (dict(value=float("inf")), "finite"),
                       (dict(device="stage_x"), "newer"), (dict(device="cslit.h"), "staff tools")]:
        sent.reset_mock()
        with pytest.raises(Refused, match=text):
            post(acq, "move", dict(device="sample_piezo_y", value=40.0, uid="u1") | body)
        sent.assert_not_awaited()


def test_a_move_by_an_old_scan_is_refused_when_the_stage_has_gone_elsewhere():
    acq = acquire(published=EDGE, pose=dict(piezo_y=900.0))
    acq.backend.controls.submit_named = AsyncMock()
    with pytest.raises(Refused, match="moved since"):
        post(acq, "move", dict(device="sample_piezo_y", value=40.0, uid="u1"))


def test_the_coarse_stage_is_moved_by_the_distance_and_slits_need_staff():
    huber = dict(EDGE, result=dict(EDGE["result"], motor="stage_x", x=[0.0, 0.5, 1.0, 1.5, 2.0], y=[1.0] * 5))
    acq = acquire(published=huber, pose=dict(stage_x=0.5))
    sent = acq.backend.controls.submit_named = AsyncMock(return_value={})
    post(acq, "move", dict(device="stage_x", value=1.25, uid="u1"))
    assert sent.await_args.args[:2] == ("mvr", ["stage_x", 0.75])
    slit = dict(EDGE, result=dict(EDGE["result"], motor="cslit_h", x=[0.0, 1.0, 2.0], y=[1.0] * 3))
    acq = acquire(published=slit)
    sent = acq.backend.controls.submit_named = AsyncMock(return_value={})
    with pytest.raises(Refused, match="staff"):
        post(acq, "move", dict(device="cslit.h", value=1.0, uid="u1"))
    post(acq, "move", dict(device="cslit.h", value=1.0, uid="u1", staff=True))
    assert sent.await_args.args[:2] == ("move_slit", ["cslit.h", 1.0])


def test_the_next_scan_can_start_by_moving_there_through_the_queue():
    acq = acquire(published=EDGE)
    post(acq, "scan", dict(scan=scan(width=50, first=40.0, uid="u1")))
    items = acq.add_batch.await_args.args[0]["items"]
    assert [(i["name"], i["args"][:2]) for i in items] == [("mv", ["sample_piezo_y", 40.0]), ("rel_scan", [["pin_diode"], "sample_piezo_y"])]
    with pytest.raises(Refused, match="through the queue"):
        post(acq, "scan", dict(now=True, scan=scan(first=40.0, uid="u1")))
    with pytest.raises(Refused, match="newer"):
        post(acq, "scan", dict(scan=scan(first=40.0, uid="gone")))
    with pytest.raises(Refused, match="must stop"):
        post(acquire(published=EDGE, status=dict(IDLE, plan_queue_mode={})), "scan", dict(scan=scan(first=40.0, uid="u1")))


def test_the_motor_of_an_analysis_is_found_by_the_names_the_data_uses():
    caps = asyncio.run(acquire().backend.controls.discover())
    assert [alignment.device_of(m, caps) for m in ("piezo_y", "sample_piezo_y", "piezo_y_user_setpoint", "stage_x", "huber_x", "cslit.h", "nothing")] == [
        "sample_piezo_y", "sample_piezo_y", "sample_piezo_y", "stage_x", "stage_x", "cslit.h", None]
