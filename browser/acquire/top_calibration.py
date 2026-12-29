"""Teach the top-down camera how the image moves with sample X and Z.

A feature chosen by a person is tracked while one stage takes small steps and returns. The fitted
matrix turns stage displacement into image pixels, as the on-axis matrix does.
"""

import asyncio
import json
import math
import os
from pathlib import Path
import time

import numpy as np

from .commissioning import Refused

BOX = 48  # half the side of the tracked square, in shown pixels
FRACTIONS = (0.5, 1, -0.5, -1)
UNITS = dict(piezo="um", huber="mm")
MAX_STEP = dict(piezo=2000, huber=2)
DEVICES = dict(piezo="sample_piezo_", huber="stage_")


def grey(image):
    return np.asarray(image.convert("L"), dtype=float)


def pick(frame, x, y):
    """The square around a click, if it can be told apart from its surroundings in every direction."""
    x, y = round(x), round(y)
    if not (BOX <= x < frame.shape[1] - BOX and BOX <= y < frame.shape[0] - BOX):
        raise Refused("Click a feature farther from the edge of the image")
    template = frame[y - BOX : y + BOX + 1, x - BOX : x + BOX + 1]
    if template.std() < 3:
        raise Refused("There is too little contrast there. Click a corner or a distinct spot")
    from skimage.feature import match_template

    reach = min(BOX, x - BOX, y - BOX, frame.shape[1] - BOX - 1 - x, frame.shape[0] - BOX - 1 - y)
    area = frame[y - BOX - reach : y + BOX + reach + 1, x - BOX - reach : x + BOX + reach + 1]
    score = match_template(area, template)
    rows, columns = np.indices(score.shape) - reach
    away = np.hypot(rows, columns) >= 12
    if away.any() and score[away].max() > 0.93:
        raise Refused("That looks the same a little farther along. Click a corner or a distinct spot, not an edge")
    return template, (float(x), float(y))


def locate(frame, template):
    from skimage.feature import match_template

    score = match_template(frame, template)
    row, column = np.unravel_index(np.argmax(score), score.shape)
    if score[row, column] < 0.6:
        raise Refused("Lost sight of the feature. Choose one that stays in view, or use a smaller step")

    def vertex(line, i):
        if not 0 < i < len(line) - 1:
            return float(i)
        a, b, c = line[i - 1 : i + 2]
        curve = a - 2 * b + c
        return i + (0.5 * (a - c) / curve if curve else 0)

    return vertex(score[row], column) + BOX, vertex(score[:, column], row) + BOX


def fit(offsets, pixels):
    """Least squares for pixel = start + matrix @ offset, with checks that it is a usable map."""
    offsets, pixels = np.asarray(offsets, float), np.asarray(pixels, float)
    design = np.column_stack([np.ones(len(offsets)), offsets])
    solution, *_ = np.linalg.lstsq(design, pixels, rcond=None)
    matrix = solution[1:].T
    error = float(np.sqrt(np.mean(np.sum((design @ solution - pixels) ** 2, axis=1))))
    travel = np.linalg.norm(matrix, axis=0) * np.abs(offsets).max(axis=0)
    if travel.min() < 5:
        raise Refused(f"The feature hardly moved in {'XZ'[int(travel.argmin())]}. It may not be on this stage, or use a larger step")
    if error > max(1.5, 0.03 * travel.max()):
        raise Refused(f"The motion does not fit a straight line (off by {error:.1f} pixels). Try another feature")
    if np.linalg.cond(matrix / np.linalg.norm(matrix, axis=0)) > 5:
        raise Refused("X and Z moved the image in almost the same direction. Try another feature")
    return matrix, error


class Store:
    """A file, for cameras set up with --live-camera-config. SMI's calibrations are in Redis."""

    def __init__(self, path):
        self.path = path

    def read(self):
        try:
            saved = json.loads(self.path.read_text())
            return {k: v for k, v in saved.items() if k in UNITS and np.shape(v["matrix"]) == (2, 2)}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return {}

    def save(self, stack, record):
        text = json.dumps({**self.read(), stack: record}, indent=2)
        temporary = self.path.with_suffix(f".{os.getpid()}.tmp")
        temporary.write_text(text)
        temporary.replace(self.path)


def store_for(config_path):
    return Store(Path(config_path).with_name("top_camera_calibration.json"))


class Calibrator:
    def __init__(self, camera, controls, wait):
        """camera: () -> TopCamera. wait: finishes the present worker command and returns it."""
        self.camera, self.controls, self.wait = camera, controls, wait
        self.message, self.task, self.stop = "", None, False

    @property
    def running(self):
        return bool(self.task and not self.task.done())

    @property
    def state(self):
        return dict(running=self.running, message=self.message)

    async def start(self, stack, x, y, size, step):
        if self.running:
            raise Refused("A calibration is already running")
        if stack not in UNITS or type(step) not in (int, float) or not 0 < step <= MAX_STEP[stack]:
            raise Refused("Choose a stage and a step of at most 2 mm")
        camera = self.camera()
        image = await asyncio.to_thread(camera.image)
        if image is None or image.size != tuple(size):
            raise Refused("The image changed. Click again")
        picked = await asyncio.to_thread(pick, grey(image), x, y)
        self.stop = False
        self.message = "Starting"
        self.task = asyncio.create_task(self._run(stack, picked, step))

    async def _move(self, stack, axis, distance):
        if not distance:
            return
        await self.controls.submit_named("mvr", [DEVICES[stack] + axis, distance],
                                         device=DEVICES[stack] + axis, value=distance)
        command = await self.wait()
        if command.get("outcome") != "completed":
            raise Refused(f"A step did not finish: {command.get('message') or command.get('state')}")

    async def _look(self, template):
        camera, asked = self.camera(), time.monotonic()
        await asyncio.sleep(0.7)  # let the stage settle, then use a frame taken after that
        while not camera.fresh_since(asked + 0.6):
            if time.monotonic() - asked > 15:
                raise Refused("No new camera image")
            await asyncio.sleep(0.2)
        image = await asyncio.to_thread(camera.image)
        if image is None:
            raise Refused("No new camera image")
        return await asyncio.to_thread(locate, grey(image), template)

    async def _run(self, stack, picked, step):
        template, start = picked
        offsets, pixels, home, problem = [(0.0, 0.0)], [start], None, None
        try:
            camera = self.camera()
            turn = await asyncio.to_thread(camera.turn)
            home = await asyncio.to_thread(camera.read_xy, stack)
            for index, axis in enumerate("xz"):
                at = 0.0
                for number, fraction in enumerate((*FRACTIONS, 0)):
                    if self.stop:
                        raise Refused("Stopped")
                    self.message = f"{axis.upper()}, step {number + 1} of 5"
                    await self._move(stack, axis, fraction * step - at)
                    at = fraction * step
                    pixels.append(await self._look(template))
                    offsets.append((at, 0.0) if axis == "x" else (0.0, at))
                    now = await asyncio.to_thread(self.camera().read_xy, stack)
                    if abs(now[index] - home[index] - at) > 0.05 * step:
                        raise Refused(f"{axis.upper()} did not reach its step. Something else may have moved it")
            matrix, error = fit(offsets, pixels)
            await asyncio.to_thread(self.camera().calibrations.save, stack, dict(
                matrix=matrix.tolist(), turn=turn, error_px=round(error, 2), step=step, units=UNITS[stack],
                made=time.strftime("%Y-%m-%d %H:%M")))
            scale = np.linalg.norm(matrix, axis=0)
            unit = "µm" if stack == "piezo" else "mm"
            self.message = (f"Calibrated {stack}: one pixel is {1 / scale[0]:.3g} {unit} in X and "
                            f"{1 / scale[1]:.3g} {unit} in Z, within {error:.1f} pixels")
        except Exception as exc:
            problem = str(exc) if isinstance(exc, (Refused, ValueError)) else f"{type(exc).__name__}. Check the camera and queue"
        if problem:
            self.message = f"Not calibrated. {problem}. Returning to the start"
            back = home is None or await self._return(stack, home, step)
            self.message = f"Not calibrated. {problem}" + ("" if back else (
                f". THE STAGE DID NOT RETURN. It started at X {home[0]:.4g}, Z {home[1]:.4g} {UNITS[stack]}"))

    async def _return(self, stack, home, step):
        """Go back by what the motors report, since the answer to the last move may be missing."""
        try:
            await self.wait()
            now = await asyncio.to_thread(self.camera().read_xy, stack)
            for axis, begin, position in zip("xz", home, now):
                if 0.001 * step < abs(begin - position) <= 2.1 * step:
                    await self._move(stack, axis, begin - position)
            now = await asyncio.to_thread(self.camera().read_xy, stack)
            return max(abs(a - b) for a, b in zip(home, now)) <= 0.05 * step
        except Exception:
            return False


def click_offset(record, pixel, center, turn):
    """How far to move X and Z so that the clicked place comes to the beam centre."""
    if record.get("turn") is not None and (turn is None or abs(turn - record["turn"]) > 1):
        raise ValueError("The Huber has turned (phi) since this calibration. Calibrate again")
    dx, dz = np.linalg.solve(record["matrix"], np.subtract(center, pixel))
    if not (math.isfinite(dx) and math.isfinite(dz)):
        raise ValueError("Invalid calibration result")
    return float(dx), float(dz)
