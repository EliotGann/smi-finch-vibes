"""Which finished scans had no beam, from what Finch saw while they ran. It says nothing about times it was not running."""

from collections import deque


class Lights:
    def __init__(self):
        self.changes = deque(maxlen=5000)  # (time, reason or None)

    def see(self, at, ring, photon):
        """`ring` in mA and the photon shutter; unknown readings change nothing."""
        if ring is None or photon not in ("open", "closed"):
            return
        reason = "no beam in the ring" if ring < 1 else "photon shutter closed" if photon == "closed" else None
        if not self.changes or self.changes[-1][1] != reason:
            self.changes.append((at, reason))

    def dark(self, start, stop):
        """Why there was no beam for at least half of the time between, or None."""
        if not start or not stop or not self.changes or self.changes[0][0] > start + 5:
            return None
        spent = {}
        for i, (at, reason) in enumerate(self.changes):
            end = self.changes[i + 1][0] if i + 1 < len(self.changes) else stop
            spent[reason] = spent.get(reason, 0) + max(0, min(end, stop) - max(at, start))
        lost = {r: t for r, t in spent.items() if r}
        return max(lost, key=lost.get) if lost and sum(lost.values()) >= (stop - start) / 2 else None
