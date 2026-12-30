"""The mask of an image is made from columns that Finch has, not by asking Tiled for each position."""

import numpy as np

import framemask


class Node:
    metadata = dict(configuration={})


class Run(dict):
    def __init__(self, status):
        super().__init__(primary=Node())
        self.metadata = dict(start=dict(uid="u"), stop=dict(exit_status=status))


def test_positions_are_read_once(monkeypatch):
    seen, asked = [], []

    def mask_for_frame(run, index, detector, **_):
        seen.append((float(run["primary"]["data"]["waxs_arc"][index]), run["baseline"]["internal"].read()["energy"][0], detector))
        return np.ones((2, 3), bool)
    monkeypatch.setattr(framemask, "mask_for_frame", mask_for_frame)
    masks = framemask.FrameMasks()

    def get(run, index):
        return masks.get("u", "waxs", index, (2, 3), run, primary=lambda: asked.append("p") or dict(waxs_arc=np.array([0.0, 20.0])),
                         baseline=lambda: asked.append("b") or dict(energy=np.array([16100.0, 16100.0])))
    run = Run("success")
    assert get(run, 1) is get(run, 1) and get(run, 0).shape == (2, 3)
    assert seen == [(20.0, 16100.0, "waxs"), (0.0, 16100.0, "waxs")] and asked == ["p", "b"]
    masks.clear()
    growing = Run(None)  # its columns are read again each time
    get(growing, 0), get(growing, 0)
    assert asked == ["p", "b"] * 3 and not masks.masks
