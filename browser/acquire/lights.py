"""Which finished scans had no beam, from what Finch saw while they ran. It says nothing about times it was not running."""

from collections import deque


class Lights:
    def __init__(self):
        self.seen = deque(maxlen=20000)  # (time, reason or None), every few seconds

    def see(self, at, ring, photon):
        """`ring` in mA and the photon shutter; unknown readings say nothing."""
        if ring is not None and photon in ("open", "closed"):
            self.seen.append((at, "no beam in the ring" if ring < 1 else "photon shutter closed" if photon == "closed" else None))

    def dark(self, start, stop):
        """Why there was no beam at half or more of the looks between, or None. A scan too short for two looks is not judged."""
        looks = [reason for at, reason in self.seen if start and stop and start <= at <= stop]
        lost = [r for r in looks if r]
        return max(set(lost), key=lost.count) if len(looks) > 1 and len(lost) * 2 >= len(looks) else None
