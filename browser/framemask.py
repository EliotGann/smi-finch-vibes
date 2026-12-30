"""The mask of one image, without asking Tiled for its positions one by one.

smi-tiled reads some twenty motor positions, each with several requests, for every image: 7 to 11 s for SAXS and
3 to 4 s for WAXS. Finch has the scan's columns already and reads the start positions in one piece, so smi-tiled gets
an object that answers like the run from those. The mask itself is still smi-tiled's.
"""

from collections import OrderedDict
import threading

import numpy as np
import pandas as pd
from smi_tiled import mask_for_frame

KEPT = 24  # masks, about 2 MB each


class Columns(dict):
    def read(self):
        return pd.DataFrame({k: np.ravel(v) for k, v in self.items() if np.ndim(v) <= 1})


class Stream:
    def __init__(self, columns, metadata):
        self.columns, self.metadata = Columns(columns), metadata

    def __getitem__(self, name):
        return self.columns if name in ("internal", "data") else self.columns[name]


class Loaded:
    """As much of a run as the mask needs."""

    def __init__(self, run, primary, baseline):
        self.metadata = run.metadata
        self.streams = dict(primary=Stream(primary, run["primary"].metadata), baseline=Stream(baseline, {}))

    def __getitem__(self, name):
        return self.streams[name]


class FrameMasks:
    def __init__(self):
        self.lock, self.runs, self.masks = threading.Lock(), OrderedDict(), OrderedDict()

    def get(self, uid, detector, index, shape, run, primary, baseline):
        """`primary` and `baseline` are functions, called only for a run not seen lately. A growing run is never kept."""
        done = bool((run.metadata.get("stop") or {}).get("exit_status"))
        key = uid, detector, index
        with self.lock:
            if done and key in self.masks:
                self.masks.move_to_end(key)
                return self.masks[key]
            loaded = self.runs.get(uid) if done else None
            if loaded is None:
                loaded = self.runs[uid] = Loaded(run, primary(), baseline())
            mask = np.asarray(mask_for_frame(loaded, index, detector, raw_shape=shape, orient_for_display=True))
            if done:
                self.masks[key] = mask
            for kept, most in ((self.runs, 8), (self.masks, KEPT)):
                while len(kept) > most:
                    kept.popitem(last=False)
            return mask

    def clear(self):
        with self.lock:
            self.runs.clear()
            self.masks.clear()
