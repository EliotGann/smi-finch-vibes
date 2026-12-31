import asyncio
from unittest.mock import AsyncMock

import pytest

from acquire import addresses, beamline_status, readbacks
from acquire.camera import AppConfig, top_camera
from acquire.commissioning import Commissioning, Refused
from acquire.queue_controls import QueueControls

IDLE = dict(manager_state="idle", re_state="idle", worker_environment_exists=True,
            worker_environment_state="idle")


def controls(status=IDLE, plans=("mv", "mvr")):
    names = ("sample_piezo_x", "stage_x", "stage_theta", "waxs", "energy", "attenuation")
    replies = {
        "plans/allowed": {"plans_allowed": dict.fromkeys(plans, {})},
        "devices/allowed": {"devices_allowed": {n: {"is_movable": True} for n in names}},
        "status": status,
    }
    send = AsyncMock(return_value={"item": {"item_uid": "receipt"}})
    return Commissioning(AsyncMock(side_effect=replies.__getitem__), send,
                         piezo_jogs=True, huber_jogs=True), send


@pytest.mark.parametrize("device, value, current", [
    ("energy", 3000, 12000), ("energy", 12000, 3000), ("energy", 4000, 12000),
    ("energy", 12000, None), ("energy", 30000, 12000),
    ("waxs", 10, 0), ("waxs", 12, 0), ("waxs", 14, 20),
    ("attenuation", 0.5, 1), ("attenuation", float("nan"), 1), ("shutter", 1, 0),
])
def test_unsafe_setpoints_send_nothing(device, value, current):
    ctl, send = controls()
    with pytest.raises(Refused):
        asyncio.run(ctl.submit_setpoint(device, value, current))
    send.assert_not_awaited()


@pytest.mark.parametrize("device, value, current", [
    ("energy", 3000, 2500), ("energy", 12000, 16100), ("waxs", 20, 0), ("attenuation", 100, None),
])
def test_setpoints_use_the_reviewed_plan(device, value, current):
    ctl, send = controls()
    asyncio.run(ctl.submit_setpoint(device, value, current))
    item = send.await_args.args[0]
    assert (item["name"], item["args"]) == ("mv", [device, value])


def test_typed_positions_are_absolute_on_the_piezo_and_relative_on_the_huber():
    ctl, send = controls()
    asyncio.run(ctl.submit_position("sample_piezo_x", 1500.0, 1000.0))
    assert send.await_args.args[0]["args"] == ["sample_piezo_x", 1500.0]
    ctl, send = controls()
    asyncio.run(ctl.submit_position("stage_x", 1.5, 1.0))
    assert (send.await_args.args[0]["name"], send.await_args.args[0]["args"]) == ("mvr", ["stage_x", 0.5])


@pytest.mark.parametrize("device, value", [("sample_piezo_x", 80000.0), ("stage_x", 40.0), ("stage_theta", 20.0)])
def test_typed_positions_have_no_distance_limit(device, value):
    ctl, send = controls()
    asyncio.run(ctl.submit_position(device, value, 0.0))
    assert send.await_args.args[0]["args"] == [device, value]


def test_a_typed_position_needs_a_readback():
    ctl, send = controls()
    with pytest.raises(Refused):
        asyncio.run(ctl.submit_position("sample_piezo_x", 1.0, None))
    send.assert_not_awaited()


@pytest.mark.parametrize("device, largest", [("sample_piezo_x", 10000), ("stage_x", 10), ("stage_theta", 1)])
def test_jogs_are_limited(device, largest):
    ctl, send = controls()
    with pytest.raises(Refused):
        asyncio.run(ctl.submit("jog", largest * 1.01, jog_device=device))
    send.assert_not_awaited()
    asyncio.run(ctl.submit("jog", largest, jog_device=device))
    send.assert_awaited_once()


@pytest.mark.parametrize("tasks, active, allowed", [(1, True, True), (1, False, False), (2, True, False)])
def test_only_a_chamber_sequence_leaves_sample_moves_available(tasks, active, allowed):
    ctl, send = controls(dict(IDLE, worker_background_tasks=tasks))
    ctl.chamber_active = AsyncMock(return_value=active)
    if allowed:
        asyncio.run(ctl.submit("jog", 500.0, jog_device="sample_piezo_x"))
        send.assert_awaited_once()
    else:
        with pytest.raises(Refused):
            asyncio.run(ctl.submit("jog", 500.0, jog_device="sample_piezo_x"))


def test_beamline_settings_wait_for_the_chamber():
    ctl, send = controls(dict(IDLE, worker_background_tasks=1))
    ctl.chamber_active = AsyncMock(return_value=True)
    with pytest.raises(Refused):
        asyncio.run(ctl.submit_setpoint("waxs", 20, 0))
    send.assert_not_awaited()


class Manager:
    """A manager that pauses when asked, or finishes first."""

    def __init__(self, finishes=False):
        self.finishes, self.sent = finishes, []
        self.status = dict(IDLE, manager_state="executing_queue", re_state="running",
                           worker_environment_state="executing_plan", running_item_uid="scan")

    async def get(self, path):
        return self.status

    async def post(self, path, body):
        self.sent.append(path)
        if path == "re/pause":
            self.status = IDLE if self.finishes else dict(
                self.status, manager_state="paused", re_state="paused")


@pytest.mark.parametrize("action, path", [("stop-plan", "re/stop"), ("abort-plan", "re/abort")])
def test_ending_a_scan_pauses_it_first(action, path):
    manager, (ctl, _) = Manager(), controls()
    asyncio.run(QueueControls(manager.get, manager.post, ctl).run(action, "scan"))
    assert manager.sent == ["re/pause", path]


def test_a_scan_that_finishes_first_is_not_stopped():
    manager, (ctl, _) = Manager(finishes=True), controls()
    with pytest.raises(Refused):
        asyncio.run(QueueControls(manager.get, manager.post, ctl).run("stop-plan", "scan"))
    assert manager.sent == ["re/pause"]


class Store:
    def __init__(self, chamber=None, busy=None):
        self.values = {3: [chamber, busy, None], 0: dict(data_session="pass-1", project_name="films",
                                                         proposal=dict(title="Films", pi_name="A. User"), cycle="2026-3")}

    def read(self, db, *keys):
        found = self.values[db]
        return [found.get(key) for key in keys] if isinstance(found, dict) else found


def snapshot(monkeypatch, store=None, **raw):
    values = dict.fromkeys((*addresses.STATUS, *readbacks.FOILS)) | raw
    monkeypatch.setattr(readbacks, "read_many", lambda pvs: values)
    monkeypatch.setattr(readbacks, "read_numbers", lambda pvs: dict.fromkeys(pvs))
    return beamline_status.beamline_status(store or Store())


def test_status_calls_missing_readings_unknown(monkeypatch):
    s = snapshot(monkeypatch)
    assert set(s["shutters"].values()) == {"unknown"} and s["chamber"]["state"] == "unknown"
    assert s["ring_current"] is None and s["energy"] is None and s["scan"] is None


def test_status_reads_live_forms(monkeypatch):
    s = snapshot(monkeypatch, front_end="Closed", photon="Not Open", fast="7.0000",
                 pressure="1.80E-03", bragg="7.04586", ring_current="0.000")
    assert set(s["shutters"].values()) == {"closed"} and s["chamber"]["state"] == "pumped"
    assert s["energy"] == pytest.approx(16150, abs=10) and (s["proposal"], s["project"], s["proposal_title"]) == ("pass-1", "films", "Films")
    s = snapshot(monkeypatch, front_end="Open", photon="Open", fast="0.0000", pressure=">1.0E+03")
    assert set(s["shutters"].values()) == {"open"} and s["chamber"]["state"] == "vented"
    assert snapshot(monkeypatch, pressure="LO<E-03")["chamber"]["state"] == "pumped"
    assert snapshot(monkeypatch, fast="3.5")["shutters"]["fast"] == "unknown"


def test_a_failed_pump_is_shown_even_at_good_pressure(monkeypatch):
    s = snapshot(monkeypatch, Store(chamber=dict(state="failed", error="valve")), pressure="1.0E-03")
    assert s["chamber"]["state"] == "failed" and s["chamber"]["error"] == "valve"


def test_top_camera_follows_the_smi_camera_or_the_file():
    smi = {"epics": {"camera_prefix": "side:", "image_protocol": "pva"}}
    assert top_camera(AppConfig.model_validate(smi)).camera_prefix == "above:"
    other = {"epics": {"camera_prefix": "test:"}}
    assert top_camera(AppConfig.model_validate(other)) is None
    named = dict(other, top_camera={"camera_prefix": "top:"})
    assert top_camera(AppConfig.model_validate(named)).camera_prefix == "top:"


def test_login_records_of_either_nslsii():
    store = Store()
    old = dict(store.values[0])
    assert beamline_status.login_records(store, "data_session") == ["pass-1"]
    store.values[0] = {**old, "smi-md-start_datetime": "2027", "smi-md-data_session": "pass-2"}
    assert beamline_status.login_records(store, "data_session", "cycle") == ["pass-2", None]
    # Logged out: the old records must not look like a login
    store.values[0] = {**old, "smi-md-start_datetime": ""}
    assert beamline_status.login_records(store, "data_session") == [None]
