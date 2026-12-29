import asyncio

import numpy as np
import pytest

from acquire.commissioning import Refused
from acquire.workstation import display_image
from test_beamline_controls import IDLE, controls

SAMPLE = dict(id="s1", name="Film", holder_id="h1")


@pytest.mark.parametrize("key, devices", [("saxs", ["pil2M"]), ("waxs", ["pil900KW"]), ("both", ["pil2M", "pil900KW"])])
def test_shots_match_the_console_commands_and_can_name_the_sample(key, devices):
    ctl, send = controls(plans=("count",))
    asyncio.run(ctl.submit_shot(key, None))
    item = send.await_args.args[0]
    assert (item["name"], item["args"]) == ("count", [devices])
    assert item["kwargs"] == {"num": 1, "md": {"sample_name": "snapshot"}}
    done = dict(item_uid="receipt", result=dict(exit_status="completed", run_uids=["run"]))
    ctl.reconcile([done])
    assert ctl.command["run_uids"] == ["run"]
    asyncio.run(ctl.submit_shot(key, SAMPLE))
    assert send.await_args.args[0]["kwargs"]["md"] == dict(sample_name="Film", sample_id="s1", holder_id="h1")


@pytest.mark.parametrize("key, sample, status", [
    ("other", None, IDLE), ("saxs", {"name": "x"}, IDLE), ("saxs", None, dict(IDLE, worker_background_tasks=1))])
def test_refused_shots_send_nothing(key, sample, status):
    ctl, send = controls(status, plans=("count",))
    with pytest.raises(Refused):
        asyncio.run(ctl.submit_shot(key, sample))
    send.assert_not_awaited()


class Stream:
    def __init__(self):
        columns, rows = np.meshgrid(np.arange(3296) % 251, np.arange(2472) % 241)
        self.frame = np.stack([columns, rows, columns], axis=2).astype(np.uint8)

    def grab_rgb(self):
        return self.frame


def test_detail_is_the_same_place_at_full_resolution():
    stream = Stream()
    whole = np.asarray(display_image(stream, False, 1280))
    assert whole.shape[:2] == (824, 1099)
    part = np.asarray(display_image(stream, False, 1280, [100, 200, 50, 40]))
    assert part.shape[:2] == (120, 150)
    assert (part[::3, ::3] == whole[200:240, 100:150]).all()
    edge = np.asarray(display_image(stream, False, 1280, [1089, 814, 10, 10]))
    assert edge.shape[:2] == (30, 30)  # the last shown column is partly outside the frame
    large = np.asarray(display_image(stream, False, 1280, [0, 0, 1000, 800]))
    assert max(large.shape) <= 3000 and large.shape[1] * 800 == large.shape[0] * 1000
    for region in ([-1, 0, 5, 5], [0, 0, 0, 5], [2000, 0, 5, 5]):
        with pytest.raises(ValueError):
            display_image(stream, False, 1280, region)
