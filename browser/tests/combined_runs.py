"""A fake Tiled run of a scan that varies several things: its readings, and one image per reading holding one number."""

import numpy as np
import pandas as pd
import xarray as xr

import science as sci


class Node:
    def __init__(self, values):
        self.values = np.asarray(values)
        self.shape, self.dtype = self.values.shape, self.values.dtype
        self.chunks = tuple((s,) for s in self.shape)

    def read(self, slice=None):
        return self.values if slice is None else self.values[slice]

    __getitem__ = read


class Fields(dict):
    def __getitem__(self, key):
        return Node(dict.__getitem__(self, key))


class Table:
    def __init__(self, columns):
        self.frame = pd.DataFrame(columns)

    def __iter__(self):
        return iter(self.frame.columns)

    def __getitem__(self, key):
        return Node(self.frame[key].to_numpy())

    def read(self):
        return self.frame


class Stream:
    metadata = {"configuration": {}}

    def __init__(self, fields):
        self.data = Fields(fields)

    def __getitem__(self, key):
        return self.data if key == "data" else self.data[key]

    def __iter__(self):
        return iter(self.data)

    def __contains__(self, key):
        return key in self.data


class Baseline:
    def __getitem__(self, key):
        return Table({"energy_energy": [13500.0], "waxs_arc": [0.0]})

    def read(self):
        return xr.Dataset.from_dataframe(Table({"energy_energy": [13500.0], "waxs_arc": [0.0]}).frame)


class CombinedRun:
    """WAXS images only, each filled with ``level[i]``; ``columns`` are what the scan recorded for every image."""

    def __init__(self, uid, columns, level):
        images = {"pil900KW_image": np.broadcast_to(np.asarray(level, dtype=np.int32)[:, None, None], (len(level), 619, 1475)).copy()}
        self.stream = Stream({**{k: np.asarray(v, dtype=float) for k, v in columns.items()}, **images})
        self.metadata = {"start": {"uid": uid, "scan_id": 1, "sample_name": "sample"}}

    def __getitem__(self, key):
        return self.stream if key == "primary" else Baseline()

    def catalog(self):
        return {f"{sci.tb.CATALOG}/{self.metadata['start']['uid']}": self}
