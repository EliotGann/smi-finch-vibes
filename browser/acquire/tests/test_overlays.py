import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from acquire import overlays, readbacks
from acquire.commissioning import Refused
from acquire.service import Acquisition

CAM = "side:"


class Ioc:
    """The overlay, ROI and routing PVs, with the links that make overlays 1 to 4 follow the ROIs."""

    def __init__(self, monkeypatch, route="TRANS1", flip="Mirror", columns=3296, rows=2472):
        self.values = {CAM + "cam1:SizeX_RBV": columns, CAM + "cam1:SizeY_RBV": rows,
                       CAM + "Pva1:NDArrayPort_RBV": route, CAM + "Trans1:Type": flip}
        for n in overlays.ON_AXIS:
            self.box(n, 1000 + n, 900, 200, 100)
            self.values[f"{CAM}Over1:{n}:Name_RBV"] = f"mark {n}"
            self.values[f"{CAM}Over1:{n}:Use_RBV"] = "Yes" if n == 4 else "No"
        self.written = []
        monkeypatch.setattr(readbacks, "read_many", lambda pvs: {
            k: None if self.values.get(pv) is None else str(self.values[pv]) for k, pv in pvs.items()})
        monkeypatch.setattr(overlays, "put", self.put)

    def box(self, n, *values):
        for field, value in zip(overlays.FIELDS.values(), values):
            self.values[f"{CAM}Over1:{n}:{field}_RBV"] = value

    def put(self, pv, value):
        self.written.append((pv.removeprefix(CAM), value))
        pv = pv.removeprefix(CAM)
        if pv.endswith(":Use"):
            self.values[CAM + pv + "_RBV"] = "Yes" if value else "No"
            return
        for key, field in overlays.ROI_FIELDS.items():
            if pv.startswith("ROI") and pv.endswith(":" + field):
                pv = f"Over1:{pv[3]}:{overlays.FIELDS[key]}"
        self.values[CAM + pv + "_RBV"] = value

    def mark(self, n=4):
        return next(m for m in overlays.read(CAM, overlays.ON_AXIS, 1280) if m["n"] == n)


def test_mark_is_in_displayed_pixels_and_follows_the_mirror(monkeypatch):
    ioc = Ioc(monkeypatch)
    ioc.box(4, 1418, 995, 291, 112)
    assert ioc.mark()["center"] == pytest.approx([(3296 - 1563.5) / 3, 1051 / 3])
    ioc = Ioc(monkeypatch, route="PS1", columns=1280, rows=960)
    ioc.box(4, 740, 410, 23, 21)
    assert ioc.mark()["center"] == [751.5, 420.5]


@pytest.mark.parametrize("route, flip", [("OTHER", "None"), ("TRANS1", "Rot90"), (None, "None")])
def test_unknown_routing_gives_no_mark(monkeypatch, route, flip):
    ioc = Ioc(monkeypatch, route=route, flip=flip)
    assert overlays.read(CAM, overlays.ON_AXIS, 1280) == []
    with pytest.raises(Refused):
        overlays.adjust(CAM, 4, overlays.ON_AXIS, 1280, move=(1, 0))
    assert not ioc.written


def test_beam_needs_exactly_one_shown_overlay(monkeypatch):
    ioc = Ioc(monkeypatch)
    assert overlays.active(overlays.read(CAM, overlays.ON_AXIS, 1280))["n"] == 4
    ioc.values[CAM + "Over1:2:Use_RBV"] = "Yes"
    assert overlays.active(overlays.read(CAM, overlays.ON_AXIS, 1280)) is None
    overlays.choose(CAM, 6)
    assert overlays.active(overlays.read(CAM, overlays.ON_AXIS, 1280))["n"] == 6


@pytest.mark.parametrize("n, target", [(4, "ROI4:MinX"), (6, "Over1:6:PositionX")])
def test_moving_right_on_screen_writes_what_moves_the_overlay(monkeypatch, n, target):
    ioc = Ioc(monkeypatch)
    before = ioc.mark(n)["center"]
    overlays.adjust(CAM, n, overlays.ON_AXIS, 1280, move=(6, 0))
    assert ioc.written == [(target, 1000 + n - 6)]  # mirrored: right on screen is a lower column
    assert ioc.mark(n)["center"] == pytest.approx([before[0] + 2, before[1]])


def test_resize_keeps_the_centre_and_a_click_sets_it(monkeypatch):
    ioc = Ioc(monkeypatch)
    before = ioc.mark()["center"]
    overlays.adjust(CAM, 4, overlays.ON_AXIS, 1280, grow=(20, 10))
    assert ioc.mark()["center"] == pytest.approx(before, abs=0.4) and ioc.mark()["pixels"] == [220, 110]
    overlays.adjust(CAM, 4, overlays.ON_AXIS, 1280, center=[300, 400])
    assert ioc.mark()["center"] == pytest.approx([300, 400], abs=0.4)


@pytest.mark.parametrize("change", [dict(move=(5000, 0)), dict(grow=(-200, 0)), dict(center=[0, 0]),
                                    dict(move=(float("nan"), 0)), dict(move=(1,))])
def test_impossible_marks_write_nothing(monkeypatch, change):
    ioc = Ioc(monkeypatch)
    with pytest.raises(Refused):
        overlays.adjust(CAM, 4, overlays.ON_AXIS, 1280, **change)
    assert not ioc.written


def test_marks_stay_put_during_a_scan_but_can_be_chosen(monkeypatch):
    ioc = Ioc(monkeypatch)
    backend = Mock()
    backend.read = AsyncMock(return_value={})
    backend.controls.motion_blocker = AsyncMock(return_value="An item is running")
    service = Acquisition(backend, {})
    camera = Mock()
    camera.epics_cfg.camera_prefix, camera.config.ui.display_max_dim = CAM, 1280
    service.get_camera = service.get_top = lambda: camera
    with pytest.raises(Refused, match="running"):
        asyncio.run(service.post("overlay", dict(camera="on-axis", n=4, move=[5, 0])))
    with pytest.raises(Refused):
        asyncio.run(service.post("overlay", dict(camera="top", n=4, show=True)))
    assert not ioc.written
    asyncio.run(service.post("overlay", dict(camera="on-axis", n=2, show=True)))
    assert ioc.mark(2)["shown"] and not ioc.mark(4)["shown"]
