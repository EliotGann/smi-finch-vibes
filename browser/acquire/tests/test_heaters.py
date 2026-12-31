"""A heating stage that nobody uses is not read, and a failed move says why."""

import json

from acquire import addresses, beamline_status as bl, readbacks
from acquire.commissioning import reason
from acquire.tests.memory_redis import MemoryRedis


def test_a_stage_that_is_not_used_is_ignored_until_it_is_used_again(monkeypatch):
    asked = []
    monkeypatch.setattr(addresses.BOOK, "table", {n: n for n in (*addresses.NAMES, *addresses.OPTIONAL)} | {"foil": "foil%s"})

    def read_numbers(pvs):
        asked.append(set(pvs))
        return {name: 60.0 for name in pvs}
    monkeypatch.setattr(readbacks, "read_numbers", read_numbers)
    monkeypatch.setattr(readbacks, "read_many", lambda pvs: dict.fromkeys(pvs))
    redis = MemoryRedis()
    store = bl.StatusStore(lambda db: redis)
    status = bl.beamline_status(store)
    assert status["lakeshore"]["temperature"] is None and status["lakeshore"]["used"] is False
    assert status["linkam"]["temperature"] == 60 and status["linkam"]["used"] is True
    bl.use_heater(store, "lakeshore", True)
    bl.use_heater(store, "linkam", False)
    status = bl.beamline_status(store)
    assert status["lakeshore"]["temperature"] == 60 and status["linkam"]["temperature"] is None and status["linkam"]["heating"] is False
    assert json.loads(redis.get(bl.HEATERS)) == {"lakeshore": True, "linkam": False}


def test_a_failed_status_is_told_by_its_cause():
    text = "Plan failed: DeviceStatus(device=attenuation, done=True, success=False)"
    trace = """Traceback (most recent call last):
TimeoutError: attenuators1_f2: attenuator did not reach 'Not Open' (last status=None)

The above exception was the direct cause of the following exception:

Traceback (most recent call last):
bluesky.utils.FailedStatus: DeviceStatus(device=attenuation, done=True, success=False)
"""
    assert reason(dict(msg=text, traceback=trace)) == "attenuators1_f2: attenuator did not reach 'Not Open' (last status=None)"
    assert reason(dict(msg=text)) == text and reason(dict(msg="no beam", traceback=trace)) == "no beam" and reason({}) == ""


def test_a_detector_that_is_off_is_told_in_words():
    trace = "RuntimeError: FAILED SOME:DET{X}cam1:Acquire: 7: 2\n\nbluesky.utils.FailedStatus: ADTriggerStatus(device=pil900KW, done=True, success=False)"
    assert reason(dict(msg="Plan failed: ADTriggerStatus(device=pil900KW, done=True, success=False)", traceback=trace)).startswith("The detector did not start its exposure. Is it switched on?")
