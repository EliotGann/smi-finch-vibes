import asyncio
from types import SimpleNamespace

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
import pytest

from acquire import top_calibration
from acquire.commissioning import Refused
from acquire.top_calibration import Calibrator, Store, click_offset

TRUE = np.array([[0.045, 0.004], [-0.003, 0.05]])  # pixels per µm, slightly turned


def scenery(seed, size, blur):
    noise = np.random.default_rng(seed).normal(0, 1, size[::-1])
    image = Image.fromarray(((noise - noise.min()) / np.ptp(noise) * 255).astype(np.uint8))
    return np.asarray(image.filter(ImageFilter.GaussianBlur(blur)), float)


class Bench:
    """A sample that moves over a background that does not, seen by a noisy camera."""

    def __init__(self, tmp_path, *, matrix=TRUE, attached=True, lose=None, stuck=None):
        self.matrix, self.attached, self.lose, self.stuck = matrix, attached, lose, stuck
        self.position, self.moves = np.array([1200.0, 5000.0]), []
        self.background = 60 + scenery(1, (640, 480), 3) / 4
        sample = Image.new("L", (640, 480), 0)
        draw = ImageDraw.Draw(sample)
        draw.rectangle((200, 180, 440, 300), fill=170)
        draw.polygon([(300, 200), (350, 215), (320, 260)], fill=90)
        draw.rectangle((230, 250, 250, 280), fill=230)
        self.sample = sample
        self.noise = np.random.default_rng(5)
        self.calibrations = Store(tmp_path / "top.json")
        self.phi = 0.2

    def image(self):
        shift = self.matrix @ (self.position - [1200.0, 5000.0]) if self.attached else (0, 0)
        moved = np.asarray(self.sample.transform(
            (640, 480), Image.Transform.AFFINE, (1, 0, -shift[0], 0, 1, -shift[1]), Image.Resampling.BICUBIC), float)
        frame = np.where(moved > 20, moved, self.background) + self.noise.normal(0, 2, (480, 640))
        return Image.fromarray(np.clip(frame, 0, 255).astype(np.uint8)).convert("RGB")

    def read_xy(self, stack):
        return list(self.position)

    def turn(self):
        return self.phi

    def fresh_since(self, moment):
        return True

    async def submit_named(self, plan, args, **_):
        device, distance = args
        axis = "xz".index(device[-1])
        self.moves.append((device, distance))
        if len(self.moves) != self.stuck:
            self.position[axis] += distance

    async def wait(self):
        return {"outcome": "completed" if len(self.moves) != self.lose else None, "state": "unknown"}


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    sleep = asyncio.sleep
    monkeypatch.setattr(top_calibration.asyncio, "sleep", lambda s: sleep(0))


def calibrate(bench, x=325, y=230, step=1000, stack="piezo"):
    async def scenario():
        calibrator = Calibrator(lambda: bench, bench, bench.wait)
        await calibrator.start(stack, x, y, (640, 480), step)
        await calibrator.task
        return calibrator
    return asyncio.run(scenario())


def test_the_fit_finds_scale_and_direction_and_brings_a_click_to_the_beam(tmp_path):
    bench = Bench(tmp_path)
    result = calibrate(bench)
    assert result.message.startswith("Calibrated piezo"), result.message
    record = bench.calibrations.read()["piezo"]
    assert np.array(record["matrix"]) == pytest.approx(TRUE, abs=0.0006)
    assert bench.position == pytest.approx([1200, 5000]) and len(bench.moves) == 10
    clicked, beam = np.array([420.0, 300.0]), np.array([310.0, 250.0])
    offset = click_offset(record, clicked, beam, turn=0.2)
    assert clicked + TRUE @ offset == pytest.approx(beam, abs=1.5)
    with pytest.raises(ValueError, match="turned"):
        click_offset(record, clicked, beam, turn=5.0)


@pytest.mark.parametrize("x, y, why", [(320, 180, "edge"), (415, 230, "contrast"), (5, 5, "edge of the image")])
def test_poor_features_are_refused_before_anything_moves(tmp_path, x, y, why):
    bench = Bench(tmp_path)
    if why == "edge":
        bench.sample = Image.new("L", (640, 480), 0)
        ImageDraw.Draw(bench.sample).rectangle((20, 180, 620, 300), fill=170)
    if why == "contrast":
        bench.sample = Image.new("L", (640, 480), 170)
    with pytest.raises(Refused, match=why):
        calibrate(bench, x, y)
    assert not bench.moves


@pytest.mark.parametrize("change, why", [
    (dict(attached=False), "hardly moved"), (dict(matrix=np.array([[0.045, 0.044], [0.03, 0.03]])), "same direction"),
    (dict(lose=3), "did not finish"), (dict(stuck=2), "did not reach")])
def test_failures_save_nothing_and_return_to_the_start(tmp_path, change, why):
    bench = Bench(tmp_path, **change)
    result = calibrate(bench)
    assert why in result.message and "DID NOT RETURN" not in result.message, result.message
    assert bench.position == pytest.approx([1200, 5000]) and not bench.calibrations.read()


def test_a_stage_that_cannot_return_says_where_it_started(tmp_path):
    bench = Bench(tmp_path, lose=2)

    async def wait():
        if len(bench.moves) > 1:
            raise Refused("no answer")
        return {"outcome": "completed"}
    bench.wait = wait
    assert "DID NOT RETURN. It started at X 1200, Z 5000 um" in calibrate(bench).message


def test_camera_preview_uses_the_saved_fit_and_the_roi4_beam_centre(tmp_path, monkeypatch):
    from acquire import overlays
    from acquire.workstation import TopCamera

    camera = TopCamera.__new__(TopCamera)
    camera.calibrations, camera.image = Store(tmp_path / "top.json"), lambda: Image.new("RGB", (640, 480))
    camera.epics_cfg = SimpleNamespace(camera_prefix="top:")
    camera.config = SimpleNamespace(ui=SimpleNamespace(display_max_dim=1280))
    camera.turn = lambda: 0.0
    monkeypatch.setattr(overlays, "read", lambda prefix, numbers, dim: [dict(n=4, center=[300, 200])] if numbers == (4,) else [])
    with pytest.raises(ValueError, match="calibrate"):
        camera.preview("piezo", 320, 240, 640, 480)
    camera.calibrations.save("huber", dict(matrix=[[50, 0], [0, 40]], turn=0.0))
    camera.calibrations.save("piezo", dict(matrix=[[0.05, 0], [0, 0.04]], turn=0.0))
    piezo = camera.preview("piezo", 320, 240, 640, 480)
    assert (piezo["dx"], piezo["dy"], piezo["units"]) == (pytest.approx(-400), pytest.approx(-1000), "um")
    huber = camera.preview("huber", 320, 240, 640, 480)
    assert (huber["dx"], huber["dy"], huber["units"]) == (pytest.approx(-0.4), pytest.approx(-1), "mm")


@pytest.mark.parametrize("stack, step", [("piezo", 2001), ("huber", 3), ("piezo", 0), ("other", 1)])
def test_steps_are_bounded(tmp_path, stack, step):
    bench = Bench(tmp_path)
    with pytest.raises(Refused):
        calibrate(bench, step=step, stack=stack)
    assert not bench.moves
