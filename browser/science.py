"""Data operations shared by the native workstation and its offline examples."""

from collections.abc import Mapping
from copy import copy
from dataclasses import asdict
import json
import math
import os
import pwd
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from time import sleep
from zipfile import ZipFile, ZIP_DEFLATED

import numpy as np
import pandas as pd
import tiled_browser as tb
from smi_browser.cache import ScanCache, get_or_fetch_image_frame, get_or_fetch_scalars
from smi_browser.data.frames import orient_frame
from smi_browser.data.scalars import derive_virtual_columns, scalars_to_dataframe
from smi_browser.models.roi import compute_roi_scalars, merge_roi_scalars, roi_slices
from smi_browser.calibrate import (
    fit_ring_peaks,
    fit_beam_offset_qspace,
    q_offset_to_pixel_delta,
    fit_multi_ring,
    q_offset_to_pixel_delta_multi,
)
from smi_browser.calibrants import load_calibrants
from smi_browser.export import export_scan, export_collection, parse_name_parts
from smi_browser import nsls2api
import smi_tiled
from smi_tiled import reduce_smi_combined, reduce_smi_gi
from smi_tiled.derived.linecuts import LineCutSpec
from smi_tiled.derived.peakfit import PeakDef
from smi_browser.models.cached_result import reduction_params_to_attrs
from smi_browser.models.reduction_params import from_result


def plain(value):
    if isinstance(value, Mapping):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (np.ndarray, np.generic)):
        return plain(value.tolist())
    if isinstance(value, (tuple, list)):
        return [plain(v) for v in value]
    if isinstance(value, bytes):
        return value.decode(errors="replace")
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if value is None or isinstance(value, (int, float, str, bool)):
        return value
    return str(value)


def key(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[\w:+-][\w.:+ -]{0,255}", value
    ):
        raise ValueError("Invalid catalog key")
    return value


def crop(array, region):
    """The part of an image that is on screen, with the numbers of its columns and rows."""
    height, width = array.shape[:2]
    if region is None:
        region = 0, width, 0, height
    x0, x1, y0, y1 = (int(v) for v in region)
    x0, y0 = max(0, min(x0, width - 1)), max(0, min(y0, height - 1))
    x1, y1 = min(width, max(x1, x0 + 1)), min(height, max(y1, y0 + 1))
    return array[y0:y1, x0:x1], np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5


def visible_frame(frame, region, cursor=None):
    """One frame as shown: every pixel of it counts for the color range, however few are sent."""
    part, x, y = crop(frame, region)
    shown = dict(image_data(part, x, y), shape=frame.shape)
    if shown["rgb"]:
        return shown
    good = part[np.isfinite(part) & (part >= 0)]
    shown["visible"] = [good.min(), good.max()] if good.size else None
    if cursor is not None:
        i, j = (int(math.floor(v)) for v in cursor)
        if 0 <= i < frame.shape[1] and 0 <= j < frame.shape[0]:
            def counts(line):
                return [None if not np.isfinite(v) or v < 0 else v for v in line.tolist()]
            shown["cross"] = dict(at=[i + 0.5, j + 0.5], label=[i, j], value=counts(frame[j, i:i + 1])[0], x=x, y=y,
                                  row=counts(frame[j, int(x[0]):int(x[-1]) + 1]),
                                  column=counts(frame[int(y[0]):int(y[-1]) + 1, i]))
    return shown


def thumbnail(frame, longest=96):
    """A picture of at most `longest` pixels along its long side, log scaled to 0..255; masked and negative pixels are left out."""
    a = np.asarray(frame, dtype=float)
    if a.ndim != 2 or not a.size:
        raise ValueError("Expected a nonempty monochrome image")
    k = max(1, math.ceil(max(a.shape) / longest))
    h, w = a.shape[0] // k * k, a.shape[1] // k * k
    a = a[:h, :w]
    a = np.where(np.isfinite(a) & (a >= 0), np.log10(np.maximum(a, 1)), np.nan)
    blocks = a.reshape(h // k, k, w // k, k)
    with np.errstate(all="ignore"):
        small = np.nanmean(blocks, axis=(1, 3))
        top = np.nanmax(small) if np.isfinite(small).any() else 0
    scaled = np.round(255 * small / top) if top > 0 else np.where(np.isfinite(small), 0, np.nan)
    return dict(z=scaled, shape=frame.shape)


def image_data(array, x=None, y=None):
    """Bound display payload only. Scientific calculations use full-resolution arrays."""
    a = np.asarray(array)
    rgb = a.ndim == 3 and a.shape[-1] in (3, 4) and min(a.shape[:2]) > 8
    if (a.ndim != 2 and not rgb) or not a.size:
        raise ValueError("Expected a nonempty monochrome image")
    height, width = a.shape[:2]
    ys, xs = max(1, math.ceil(height / 384)), max(1, math.ceil(width / 512))
    return dict(
        z=a[::ys, ::xs],
        x=(np.arange(width) + 0.5 if x is None else x)[::xs],
        y=(np.arange(height) + 0.5 if y is None else y)[::ys],
        shape=a.shape,
        rgb=rgb,
    )


def detector_node(run, stream, field):
    # Physical array paths can be resolved without opening the stream and
    # constructing its flattened column mapping. Older virtual layouts need
    # the stream client to resolve the field instead.
    try:
        return run[stream, field]
    except (KeyError, TypeError):
        node = run[stream]
        try:
            return node[field]
        except KeyError:
            return node["data"][field]


def node_shape(node):
    shape = getattr(node, "shape", None)
    return tuple(node.structure().shape if shape is None else shape)


class BrowseRun:
    """Only handles/structure for one run and its most recently used stream."""

    def __init__(self, run):
        self.run = run
        self.stream = None
        self.arrays = {}
        self.table = None
        self.discovered = False

    def use_stream(self, stream):
        if self.stream != stream:
            self.stream = stream
            self.arrays = {}
            self.table = None
            self.discovered = False

    def discover(self, stream):
        self.use_stream(stream)
        if self.discovered:
            return
        try:
            base = getattr(self.run[stream], "base", None)
        except KeyError:
            base = None
        if base is not None:
            arrays, tables = {}, []
            for name, child in base.items():
                family = getattr(child, "structure_family", None)
                if family == "table":
                    tables.append(child)
                elif family == "array" and len(node_shape(child)) >= 3:
                    arrays[name] = child
                else:
                    break  # nonstandard composite; retain the existing stream reader
            else:
                if len(tables) == 1:
                    self.table = tables[0]
                    self.arrays.update(arrays)
        self.discovered = True

    def detector(self, stream, field):
        self.use_stream(stream)
        if field not in self.arrays:
            self.arrays[field] = detector_node(self.run, stream, field)
        return self.arrays[field]


def scalar_frame(run, stream, uid, browse=None):
    browse = browse or BrowseRun(run)
    browse.discover(stream)
    info = tb.stream_info_for(run, stream) if browse.table is None else None

    def fetch():
        if browse.table is not None:
            return tb.fetch_scalars(run, stream, _dataset=browse.table.read())
        return (
            tb.fetch_scalars(run, stream, _dataset=info["dataset"])
            if info["dataset"] is not None
            else {}
        )

    # Never freeze a growing run's table in the on-disk read cache.
    complete = bool((run.metadata.get("stop") or {}).get("exit_status"))
    values = get_or_fetch_scalars(uid, stream, fetch) if complete else fetch()
    df = scalars_to_dataframe(values)
    for name in df.select_dtypes(include="object"):
        df[name] = df[name].map(
            lambda v: v.decode(errors="replace") if isinstance(v, bytes) else v
        )
    for col in ("seq_num", "time"):
        if col in df:
            order = pd.to_numeric(df[col], errors="coerce")
            if order.notna().all():
                df = df.iloc[np.argsort(order.to_numpy(), kind="stable")].reset_index(
                    drop=True
                )
                break
    df = merge_roi_scalars(derive_virtual_columns(df), ScanCache(uid).read_rois(stream))
    if "frame" not in df:
        df.insert(0, "frame", np.arange(len(df)))
        df.attrs["frame_is_index"] = True  # not recorded by the scan: nothing it varied
    images = (
        {k: node_shape(node) for k, node in browse.arrays.items()}
        if info is None
        else {k: info["fields"][k] for k in info["images"]}
    )
    return df, images


def baseline(run):
    rows = []
    if "baseline" in tb.stream_names(run):
        for k, v in tb.fetch_scalars(run, "baseline").items():
            values = np.ravel(v)
            if values.size:
                rows.append(
                    dict(
                        source="baseline",
                        field=k,
                        before=values[0],
                        after=values[-1] if len(values) > 1 else None,
                    )
                )
    for k, v in tb.fetch_primary_config(run).items():
        rows.append(dict(source="config", field=k, before=v, after=None))
    return rows


def read_slice(node, selection):
    # Tiled ArrayClient.read(slice=...) encodes the slice in the HTTP request.
    # Never call read() and then index the returned NumPy/Dask stack.
    if hasattr(node, "read") and getattr(node, "structure_family", None) == "array":
        return np.asarray(node.read(slice=selection))
    selected = node[selection]
    return np.asarray(selected.read() if hasattr(selected, "read") else selected)


def reader(run, uid, stream, field, live=False, node=None):
    if node is None:
        node = detector_node(run, stream, field)
    shape = node_shape(node)
    if len(shape) < 3 or not shape[0]:
        raise ValueError("Detector has no frames")

    def fetch(index):
        if not 0 <= index < shape[0]:
            raise ValueError("Frame is outside this stream")

        def single(i):
            frame = read_slice(node, i)
            while frame.ndim > 2 and frame.shape[0] == 1:
                frame = frame[0]
            return frame

        raw = (
            single(index)
            if live or (len(shape) == 4 and shape[-1] in (3, 4))
            else get_or_fetch_image_frame(
                uid, field, index, stream=stream, n_frames=shape[0], fetch_one_fn=single
            )
        )
        if raw is None:
            raise ValueError("Frame is unavailable")
        while raw.ndim > 2 and not (
            raw.ndim == 3 and raw.shape[-1] in (3, 4) and min(raw.shape[:2]) > 8
        ):
            raw = raw[0]
        return orient_frame(raw, field)

    return shape[0], fetch


def roi_job(run, uid, stream, field, rois, cancel, progress, node=None):
    n, fetch = reader(run, uid, stream, field, node=node)
    shape = fetch(0).shape
    if len(shape) != 2:
        raise ValueError("Select a monochrome detector for ROI statistics")
    if not 1 <= len(rois) <= 64:
        raise ValueError("Specify 1–64 named rectangles")

    def update(i, total):
        progress("ROI frames", i, total)
        if i < total:
            cancel.wait(0.1)

    columns, failed = compute_roi_scalars(
        rois, shape, n, fetch, cancel=cancel, progress=update
    )
    ScanCache(uid).write_rois(stream, field, rois, shape, columns, failed)
    return {"frames": n, "failed": failed}


def roi_stack_histogram(read, n, uid, stream, field, roi, cancel, progress):
    """Pool cropped frames into common bins using the saved stack extrema."""
    saved = ScanCache(uid).read_rois(stream).get(field, {})
    counts = saved.get('columns', {}).get(roi['name'] + ':count')
    if roi not in saved.get('rois', []) or counts is None or len(counts) != n:
        raise ValueError('Compute ROI scalars for this rectangle and stack first')
    valid = counts > 0
    if not np.any(valid):
        raise ValueError('No finite pixels in this ROI across the stack')
    columns = saved['columns']
    edges = np.histogram_bin_edges([], bins=80, range=(columns[roi['name']+':min'][valid].min(),
                                                       columns[roi['name']+':max'][valid].max()))
    region, = roi_slices([roi], saved['shape'])
    bins = np.zeros(80, dtype=np.int64)
    for i in range(n):
        if i and cancel.wait(.1):
            raise CancelledError()
        progress('ROI histogram frames', i, n)
        if valid[i]:
            image = read(i)
            if tuple(image.shape) != tuple(saved['shape']):
                raise ValueError('Detector shape changed; recompute ROI scalars')
            frame_counts, _ = np.histogram(image[region], bins=edges)
            if frame_counts.sum() != counts[i]:
                raise ValueError('ROI pixels changed; recompute ROI scalars')
            bins += frame_counts
    progress('ROI histogram frames', n, n)
    return dict(uid=uid, stream=stream, field=field, roi=roi, frames=n, failed=saved['failed'],
                histogram=dict(x=(edges[:-1]+edges[1:])/2, y=bins))


# Since smi-tiled can use Finch's login it also splits pixels by itself and can put scans on one grid.
NEW_SMI_TILED = hasattr(smi_tiled, "export_profiles")
# Newer still, smi-tiled names what a scan varies and merges one value of each.
SCAN_AXES = getattr(smi_tiled, "scan_axes", None)


def varied(table):
    """What a scan varies, from its table of readings, as smi-tiled names it. Empty without a smi-tiled that knows."""
    if SCAN_AXES is None:
        return []
    n = len(table)
    columns = {k: table[k].to_numpy() for k in table.columns if pd.api.types.is_numeric_dtype(table[k])}
    if "frame" in columns and table.attrs.get("frame_is_index"):
        del columns["frame"]
    return SCAN_AXES.varied_axes(columns, n)


def scan_axes(table):
    """The choices to offer for a scan (axis, label, unit, values, the first one, how many there are) and each image in
    words. A series of hundreds of images lists only its first value: the others are reached with the slider."""
    axes = varied(table)
    many = SCAN_AXES.MAX_CHOICES if SCAN_AXES else 0
    return dict(axes=[dict(name=a["name"], label=a["label"], unit=a["unit"], first=a["values"][a["index"][0]], count=len(a["values"]),
                           values=a["values"] if len(a["values"]) <= many else a["values"][a["index"][0]:][:1])
                      for a in axes if a["choice"]],
                labels=SCAN_AXES.labels(axes, len(table)) if axes else [""] * len(table),
                series=series_axis(axes))


def series_axis(axes):
    """The axis a series of images is drawn against, by default: the elapsed time, else the number of the image."""
    named = {a["name"]: a for a in axes}
    return next((n for n in ("elapsed", "frame") if n in named), None)


def single_image_files(result, table, folder):
    """The curves of the single images, not spliced, as one table: q and a column for each image, named by what it is."""
    stack = getattr(result, "per_frame_iq", None)
    if stack is None or "I" not in stack:
        return []
    labels = scan_axes(table)["labels"] if len(table) == stack.sizes["frame"] else [""] * stack.sizes["frame"]
    columns = {"q (1/nm)": stack.q.values}
    for part, words in (("I", "I"), ("saxs_I", "SAXS"), ("waxs_I", "WAXS")):
        if part in stack and (part == "I" or np.isfinite(stack[part].values).any()):
            for i in range(stack.sizes["frame"]):
                columns[f"{words} image {i + 1}" + (f": {labels[i]}" if labels[i] else "")] = stack[part].isel(frame=i).values
    pd.DataFrame(columns).to_csv(folder / "iq_single_images_not_spliced.csv", index=False)
    return ["iq_single_images_not_spliced.csv"]


def background_files(result, link, other, folder):
    """What went into the export about the background of a scan: who it is, the factor, and the subtraction."""
    if not link:
        return []
    note = dict(background_scan_id=link.get("reference_name"), background_uid=link["reference"], factor=link["factor"],
                made=link.get("made"), subtracted=f"I - factor * I_background, on the q of the scan; the raw data are not changed")
    iq, other_iq = getattr(result, "merged_iq", None), getattr(other, "merged_iq", None)
    files = ["background.json"]
    if iq is not None and other_iq is not None:
        q, y = iq.q.values, iq.I.values
        below = np.interp(q, other_iq.q.values, other_iq.I.values, left=np.nan, right=np.nan)
        pd.DataFrame({"q (1/nm)": q, "I": y, "I_background": below, f"I - {link['factor']:g} x I_background": y - link["factor"] * below}
                     ).to_csv(folder / "iq_background_subtracted.csv", index=False)
        files.append("iq_background_subtracted.csv")
    (folder / "background.json").write_text(json.dumps(note, indent=1))
    return files


def with_varied(result, table):
    """The result with what the scan varied beside each per-image curve, and the names of those columns: the files then
    say which image is which, also for a result that was read back from the cache."""
    stack = getattr(result, "per_frame_iq", None)
    columns = [a["column"] for a in varied(table)][:3]
    if stack is None or not columns or stack.sizes.get("frame") != len(table):
        return result, None
    result = copy(result)
    object.__setattr__(result, "per_frame_iq", stack.assign({c: ("frame", table[c].to_numpy()) for c in columns if c not in stack}))
    return result, columns


def merged_text(merged):
    """In words, what the merged curve and maps hold: which images, and the value chosen for each axis."""
    if not merged or SCAN_AXES is None or merged["images"] == merged["of"] and not merged["chosen"]:
        return ""
    names = {a[0]: a for a in SCAN_AXES.AXES}
    chosen = ", ".join(
        f"{names[k][1]} " + ("averaged" if v == "all" else SCAN_AXES.number(v, names[k][2]))
        for k, v in merged["chosen"].items() if k in names)
    return f"{merged['images']} of {merged['of']} images" + (f": {chosen}" if chosen else "")


def merged_frames(result, params=None):
    """What the merged products of a result hold, as saved by smi-tiled, or None for a result made without that."""
    found = getattr(result, "merged_frames", None) or (getattr(result, "reduction_parameters", None) or {}).get("merged_frames")
    if found is None and (params or {}).get("gi_merged_frames"):
        found = json.loads(params["gi_merged_frames"])
    return found


def intensity_unit(params, result=None):
    """What a value of I(q) means: a mean over pixels for one image, not divided by exposure, beam or transmission,
    unless the images of the scan were taken for different times: then it is per second."""
    grazing = (params or {}).get("geometry") == "grazing" or (params or {}).get("solid_angle_correction") is False
    unit = "counts per pixel" if grazing else "counts per steradian"
    seconds = ((from_result(result) or {}).get("corrections") or {}).get("exposure_normalised")
    return f"{unit}, per second" if seconds else f"{unit}, per image"


def reduction(uid, geometry, settings, progress, client=None):
    # Only analysis options are accepted: connection, cache paths, output stores,
    # progress and UID belong to the workstation, not the browser request.
    common = {
        "n_qxy",
        "n_qz",
        "theta_offset",
        "n_q",
        "n_chi",
        "solid_angle_correction",
        "saxs_beam_delta_px",
        "waxs_beam_delta_px",
        "saxs_distance_delta_mm",
        "incident_angle_deg",
        "dezinger_threshold",
        "dezinger_kernel",
        "pixel_splitting",
        "cache_geometry",
        "waxs_beam_col_per_arc_deg",
        "beamstop_max_abs_arc_deg",
        "saxs_mask",
        "waxs_mask",
        "saxs_kwargs",
        "waxs_kwargs",
        "waxs_cal_overrides",
        "saxs_q_cutoff",
        "saxs_agbh_ring_order",
        "saxs_q_margin_fraction",
        "line_cuts",
        "peak_fits",
        "backend_options",
        "select",
    }
    unknown = settings.keys() - common
    if unknown:
        raise ValueError("Unsupported reduction options: " + ", ".join(sorted(unknown)))
    params = dict(settings)
    for k in (
        "saxs_mask",
        "waxs_mask",
        "saxs_kwargs",
        "waxs_kwargs",
        "waxs_cal_overrides",
        "backend_options",
    ):
        if k in params and not isinstance(params[k], dict):
            raise ValueError(f"{k} must be a JSON object")
    if "select" in params:
        if SCAN_AXES is None:
            raise ValueError("Choosing one value of an axis needs a newer smi-tiled")
        if not isinstance(params["select"], dict):
            raise ValueError("select must be a JSON object")
    split = params.get("pixel_splitting", 1)
    if not (split == "auto" and NEW_SMI_TILED and geometry == "transmission") and (type(split) is not int or not 1 <= split <= 8):
        raise ValueError("pixel_splitting must be 1–8")
    for k in ("n_q", "n_chi", "n_qxy", "n_qz"):
        if k in params and (type(params[k]) is not int or not 2 <= params[k] <= 8192):
            raise ValueError(f"{k} must be 2–8192")
    if "line_cuts" in params:
        params["line_cuts"] = [LineCutSpec(**s) for s in params["line_cuts"]]
    if "peak_fits" in params:
        params["peak_fits"] = [PeakDef(**s) for s in params["peak_fits"]]
    if geometry == "grazing":
        fn = reduce_smi_gi
    elif geometry == "transmission":
        fn = reduce_smi_combined
        params.setdefault("n_q", 3000)
        if NEW_SMI_TILED:
            params.setdefault("pixel_splitting", "auto")  # no gaps between pixels wider than a bin
            params.update(populate_disk_cache=False, image_cache_path=None)  # reading again is faster than keeping
    else:
        raise ValueError("Unknown geometry")
    return fn(
        uid=uid, tiled_uri=tb.TILED_URI, catalog=tb.CATALOG, progress=progress,
        **({"client": client} if client is not None and NEW_SMI_TILED else {}), **params
    )


def map_profile(array, x, y, data):
    """Sample source bins, not the decimated or log-transformed screen image."""
    from scipy.ndimage import map_coordinates

    width = int(data.get('width', 1))
    points = np.asarray(data['line'], dtype=float)
    if not 1 <= width <= 100 or points.shape != (4,) or not np.isfinite(points).all():
        raise ValueError('Choose two endpoints and a width of 1–100 bins')
    x, y = np.asarray(x, float), np.asarray(y, float)
    def indices(axis, ends):
        bins = np.arange(len(axis))
        if axis[0] > axis[-1]:
            axis, bins = axis[::-1], bins[::-1]
        if not np.isfinite(axis).all() or np.any(np.diff(axis) <= 0):
            raise ValueError('A line profile requires monotonic map coordinates')
        return np.interp(ends, axis, bins)

    x0, x1 = indices(x, points[::2])
    y0, y1 = indices(y, points[1::2])
    if data['tool'] in ('Horizontal', 'Vertical'):
        horizontal = data['tool'] == 'Horizontal'
        axis, cross, center = (x, y, y0) if horizontal else (y, x, x0)
        # An explicitly drawn band includes the source bin centers inside it.
        # A click instead selects a width in source bins, clipped at the edge.
        if data.get('band'):
            low, high = sorted(points[1::2] if horizontal else points[::2])
            bins = np.flatnonzero((cross >= low) & (cross <= high))
            if not bins.size:
                bins = [int(np.argmin(abs(cross - (low + high) / 2)))]
            first, stop = int(bins[0]), int(bins[-1]) + 1
        else:
            first = int(np.floor(center + .5)) - width // 2
            first, stop = max(0, first), min(len(cross), first + width)
        strip = array[first:stop, :] if horizontal else array[:, first:stop].T
        strip = np.asarray(strip, dtype=float)
        valid = np.isfinite(strip)
        count = valid.sum(axis=0)
        signal = np.where(valid, strip, 0).sum(axis=0)
        mean = np.divide(signal, count, out=np.full(len(axis), np.nan), where=count > 0)
        center = (cross[first] + cross[stop - 1]) / 2
        centers = np.full(len(axis), center)
        coords = (axis, centers) if horizontal else (centers, axis)
        return dict(x=axis, y=mean, coordinates=np.column_stack(coords),
                    bounds=[cross[first], cross[stop-1]], bins=stop-first)
    length = np.hypot(x1 - x0, y1 - y0)
    if length == 0:
        raise ValueError('Choose a nonzero line')
    n = min(16384, int(np.ceil(length)) + 1)
    cols, rows = np.linspace(x0, x1, n), np.linspace(y0, y1, n)
    offsets = np.arange(width)[:, None] - (width - 1) / 2
    coords = [rows + offsets * (x1 - x0) / length, cols - offsets * (y1 - y0) / length]
    # Ignore unsupported bins rather than treating them as zero or replicating edges.
    a = np.asarray(array, float)
    valid = np.isfinite(a)
    counts = map_coordinates(valid.astype(float), coords, order=1).sum(axis=0)
    values = map_coordinates(np.where(valid, a, 0), coords, order=1).sum(axis=0)
    mean = np.divide(values, counts, out=np.full(n, np.nan), where=counts > 0)
    xx = np.interp(cols, np.arange(len(x)), x)
    yy = np.interp(rows, np.arange(len(y)), y)
    return dict(x=np.linspace(0, length, n), y=mean, coordinates=np.column_stack([xx, yy]))


def result_maps(result, frame):
    if hasattr(result, 'summed'):
        image = result.summed if frame is None else result.frames[frame]
        yield 'qxy / qz', np.asarray(image).T, result.qxy_grid, result.qz_grid
    elif frame is None or not getattr(result, 'per_frame_qchi', None):
        ds = result.merged_qchi
        if ds is not None:
            yield 'q / chi', ds.intensity.transpose('chi', 'q'), ds.q.values, ds.chi.values
        stack = getattr(result, 'per_frame_iq', None)
        if stack is not None:
            yield 'q / frame', stack.I.transpose('frame', 'q'), stack.q.values, stack.frame.values
    else:
        for name, ds in (getattr(result, 'per_frame_qchi', None) or {}).items():
            da = ds.intensity.isel(frame=frame).transpose('chi', 'q')
            yield name, da, da.q.values, da.chi.values


def result_profile(result, data):
    for name, array, x, y in result_maps(result, data.get('frame')):
        if name == data['name']:
            return map_profile(array, x, y, data)
    raise ValueError('Map unavailable; refresh the result')


def products(result, frame=None):
    curves, maps = {}, {}
    for name, array, x, y in result_maps(result, frame):
        maps[name] = image_data(array, x, y)
    if not hasattr(result, 'summed'):
        iq = result.merged_iq if frame is None else result.per_frame_iq
        if iq is not None:
            if frame is not None:
                iq = iq.isel(frame=frame)
            for name in ("I", "saxs_I", "waxs_I"):
                if name in iq:
                    curves[name] = dict(x=iq.q.values, y=iq[name].values)
    extra = {}
    for name, ds in (getattr(result, "line_cuts", None) or {}).items():
        if "frame" in ds.dims:
            ds = (
                ds.mean("frame", keep_attrs=True)
                if frame is None
                else ds.isel(frame=frame)
            )
        extra[name] = ds.to_dict(data="list")
    peaks = getattr(result, "peak_fits", None)
    if peaks is not None:
        extra["peak fits"] = peaks.to_dict(data="list")
    stack = getattr(result, "per_frame_iq", None)
    lengths = [ds.sizes['frame'] for ds in (getattr(result, 'per_frame_qchi', None) or {}).values()]
    if stack is not None:
        lengths.append(stack.sizes['frame'])
    if hasattr(result, 'summed'):
        lengths.append(len(result.frames))
    return dict(curves=curves, maps=maps, derived=extra, frame_count=min(lengths, default=0),
                map_frames=bool(hasattr(result, 'summed') or getattr(result, 'per_frame_qchi', None)))


def curve_fit_data(x, y, kind):
    from scipy.optimize import curve_fit
    from scipy.special import erf

    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    finite = np.isfinite(x) & np.isfinite(y)
    x, y = x[finite], y[finite]
    if np.unique(x).size < 4 or np.ptp(y) == 0:
        raise ValueError("At least four distinct X values and varying Y are needed")
    order = np.argsort(x, kind="stable")
    x, y = x[order], y[order]
    if kind == "Gaussian":

        def model(x, a, c, s, b):
            return b + a * np.exp(-0.5 * ((x - c) / s) ** 2)

        initial = (np.ptp(y), x[np.argmax(y)], np.ptp(x) / 8, y.min())
    elif kind == "Knife edge":

        def model(x, a, c, s, b):
            return b + a * erf((x - c) / (np.sqrt(2) * s))

        mid = (y.max() + y.min()) / 2
        initial = ((y[-1] - y[0]) / 2, x[np.argmin(abs(y - mid))], np.ptp(x) / 10, mid)
    else:
        raise ValueError("Unknown fit model")
    params, _ = curve_fit(model, x, y, p0=initial, maxfev=5000)
    return dict(
        x=x,
        y=model(x, *params),
        center=params[1],
        fwhm=abs(params[2]) * np.sqrt(8 * np.log(2)),
    )


def calibrate(
    result,
    detector,
    standard,
    order,
    half_width,
    wavelength,
    distance,
    pixel,
    orders=None,
    chi_min=-180,
    chi_max=180,
    snr_threshold=3,
    bg_order=1,
    q_window=None,
):
    if detector not in ("saxs", "waxs") or getattr(result, detector, None) is None:
        raise ValueError("No transmission map for the requested detector")
    if not all(
        np.isfinite(v) and v > 0 for v in (wavelength, distance, pixel, half_width)
    ):
        raise ValueError("Supply positive finite fit width and geometry values")
    calibrant = load_calibrants()[standard]
    if (
        chi_min >= chi_max
        or snr_threshold <= 0
        or int(bg_order) != bg_order
        or not 0 <= bg_order <= 3
    ):
        raise ValueError("Check chi bounds, minimum SNR and background order (0–3)")
    fit_options = dict(
        chi_min=chi_min,
        chi_max=chi_max,
        snr_threshold=snr_threshold,
        bg_order=int(bg_order),
    )
    if orders and len(orders) > 1:
        fitted = fit_multi_ring(
            result.merged_qchi,
            orders=orders,
            expected_q={i: calibrant.q(i) for i in orders},
            q_half_width=half_width,
            **fit_options,
        )
        value = asdict(
            q_offset_to_pixel_delta_multi(
                fitted,
                wavelength_nm=wavelength,
                distance_mm=distance,
                pixel_mm=pixel,
                chi_convention=f"smi_{detector}",
            )
        )
        value.pop("peak_fits")
        value["observations"] = [
            dict(order=i, chi=p.chi_deg, q=p.q_peak, center=fitted.q0_per_ring[i])
            for i, p in fitted.peak_fits.items()
            if i in fitted.q0_per_ring
        ]
        return value
    if q_window:
        order = calibrant.nearest(sum(q_window) / 2)
    q = calibrant.q(order)
    q_min, q_max = q_window or (q - half_width, q + half_width)
    fitted = fit_ring_peaks(result.merged_qchi, q_min=q_min, q_max=q_max, **fit_options)
    if fitted.n_accepted < 8:
        raise ValueError("Fewer than eight chi slices passed the ring fit")
    fit = fit_beam_offset_qspace(fitted.chi_deg, fitted.q_peak, ring_q_expected=q)
    value = asdict(
        q_offset_to_pixel_delta(
            fit,
            wavelength_nm=wavelength,
            distance_mm=distance,
            pixel_mm=pixel,
            chi_convention=f"smi_{detector}",
        )
    )
    value["observations"] = [
        dict(order=order, chi=fitted.chi_deg, q=fitted.q_peak, center=fit.q0)
    ]
    return value


def cache_result(uid, result, params):
    """Write the numeric subsets supported by the classic ScanCache loader."""
    arrays = {}
    attrs = {**params, **reduction_params_to_attrs(from_result(result))}
    if hasattr(result, "summed"):
        for src, target in [
            ("frames", "frames"),
            ("summed", "summed"),
            ("qxy_grid", "qxy"),
            ("qz_grid", "qz"),
            ("scan_motor_values", "scan_motor_values"),
            ("alpha_i_deg", "alpha_i_deg"),
        ]:
            arrays["gi_" + target] = np.asarray(getattr(result, src))
        for name in ("scan_motor", "alpha_i_source", "sample_name"):
            attrs["gi_" + name] = getattr(result, name)
        if merged_frames(result):
            attrs["gi_merged_frames"] = json.dumps(merged_frames(result))
    else:
        for ds, prefix, keys in [
            (result.merged_iq, "iq", ("q", "I", "saxs_I", "waxs_I", "counts")),
            (result.merged_qchi, "qchi", ("q", "chi", "intensity")),
            (result.per_frame_iq, "pf_iq", ("q", "I", "saxs_I", "waxs_I")),
        ]:
            if ds is not None:
                arrays.update({f"{prefix}_{k}": ds[k].values for k in keys if k in ds})
    cache = ScanCache(uid)
    cache.write_reduction(arrays, attrs)
    if getattr(result, "peak_fits", None) is not None:
        cache.write_peakfit_dataset(result.peak_fits)


def proposal_location(catalog, uids, subdirectory=""):
    try:
        account = pwd.getpwuid(os.geteuid()).pw_name
    except KeyError:
        raise ValueError(
            "Cannot identify the OS account. Launch Finch as your personal proposal user."
        ) from None
    if account == "xf12id":
        raise ValueError(
            "Proposal export requires launching Finch as your personal OS account, not xf12id."
        )
    scope = set()
    for i, uid in enumerate(uids):
        if i:
            sleep(0.1)
        start = catalog[uid].metadata.get("start", {})
        scope.add(
            (
                start.get("data_session"),
                start.get("cycle"),
                start.get("project_name") or "",
            )
        )
    if len(scope) != 1:
        raise ValueError(
            "Select scans from a single proposal, cycle and project for a workstation export"
        )
    session, cycle, project = scope.pop()
    if not session or not cycle:
        raise ValueError("Run metadata lacks a proposal or cycle; use ZIP download")
    if not re.fullmatch(r"pass-\d+", session):
        raise ValueError("No valid proposal data session")
    entries = nsls2api.fetch_proposal_directories(session.removeprefix("pass-"))
    paths = {
        e["path"]
        for e in entries
        if str(e.get("beamline")).lower() == "smi"
        and e.get("cycle") == cycle
        and e.get("path")
    }
    if len(paths) != 1:
        raise ValueError(
            "No unique SMI proposal directory for this cycle; use ZIP download"
        )
    base = Path(paths.pop())
    if not base.is_absolute() or not base.is_dir():
        raise ValueError("Proposal directory is unavailable to this OS account")
    base = base.resolve(strict=True)
    if subdirectory:
        parts = [key(p) for p in subdirectory.split("/")]
    else:
        parts = ["projects", *([key(project)] if project else []), "analysis"]
    target = base.joinpath(*parts)
    parent = target
    while parent != base and not parent.exists():
        parent = parent.parent
    if (
        target.resolve() != target
        or not parent.is_dir()
        or not os.access(parent, os.W_OK | os.X_OK, effective_ids=True)
    ):
        raise ValueError(
            f"No writable proposal destination for OS account {account}. Tiled login does not grant filesystem access."
        )
    return base, target


def export_zip(
    destination,
    catalog,
    uids,
    stream,
    results,
    formats,
    collection=False,
    labels=None,
    *,
    settings=None,
):
    settings = settings or {}
    basename = settings.get("basename") or ("collection" if collection else "scan")
    # Only known substitutions and filename characters; no path components.
    literal = re.sub(r"\{(?:uid|uid_short|sample_name|scan_id)\}", "field", basename)
    if not re.fullmatch(r"[\w-][\w .-]{0,100}", literal):
        raise ValueError(
            "Use a filename with optional {uid}, {uid_short}, {sample_name}, {scan_id}"
        )
    frame_fields = settings.get("frame_fields", [])
    if not isinstance(frame_fields, list) or len(frame_fields) > 3:
        raise ValueError("Choose up to three frame labels")
    with TemporaryDirectory(dir=destination.parent) as staging:
        root = Path(staging)
        if collection:
            if any(uid not in results for uid in uids):
                raise ValueError(
                    "Reduce each collection member before a combined export"
                )
            pairs = [(uid, results[uid][0]) for uid in uids]
            if any(getattr(result, "merged_iq", None) is None for _, result in pairs):
                raise ValueError(
                    "A collection export requires a transmission I(q) for each scan"
                )
            one_grid = settings.get("common_grid") is True
            if one_grid and not NEW_SMI_TILED:
                raise ValueError("One q grid for all scans needs a newer smi-tiled")
            if not one_grid and any(
                not np.array_equal(
                    result.merged_iq.q.values, pairs[0][1].merged_iq.q.values
                )
                for _, result in pairs[1:]
            ):
                raise ValueError(
                    "These scans have different q values. Tick “One q grid for all scans”, or export them one by one."
                )
            if "h5" in formats and not one_grid:
                reference = pairs[0][1].merged_qchi
                if reference is None or any(
                    result.merged_qchi is None
                    or any(
                        not np.array_equal(result.merged_qchi[axis], reference[axis])
                        for axis in ("q", "chi")
                    )
                    for _, result in pairs[1:]
                ):
                    raise ValueError(
                        "Combined HDF5 requires maps on matching q and chi coordinates; export individual scans instead."
                    )
            records = []
            for idx, uid in enumerate(uids):
                if idx:
                    sleep(0.1)
                records.append(plain(dict(catalog[uid].metadata)))
            names = parse_name_parts(
                [str(md.get("start", {}).get("sample_name", "")) for md in records]
            )
            if settings.get("auto_names"):
                basename = names["suggested_basename"] or "collection"
                labels = [s or uid for s, uid in zip(names["suggested_labels"], uids)]
            if not labels:
                labels = [f"{s.get('scan_id', 'scan')}_{re.sub(r'[{].*', '', str(s.get('sample_name') or '')).strip('_ ')[:40]}".rstrip("_")
                          for s in (md.get("start", {}) for md in records)]
            if len(labels) != len(uids):
                raise ValueError("Provide one label per scan")
            safe_labels = [re.sub(r"[^\w.-]", "_", label) for label in labels]
            labels = [
                f"{label}_{uid}"
                if safe_labels.count(safe) > 1 or safe in (".", "..", "")
                else label
                for label, safe, uid in zip(labels, safe_labels, uids)
            ]
            if one_grid:
                smi_tiled.export_profiles({label: result.merged_iq for label, (_, result) in zip(labels, pairs)},
                                          root / f"{basename}_one_q_grid.dat", common_grid=True)
            else:
                export_collection(
                    out_dir=root,
                    results=pairs,
                    scan_labels=labels,
                    basename=basename,
                    formats=formats,
                    metadata_list=records,
                    params_list=[results[k][1] for k in uids],
                )
        else:
            for index, uid in enumerate(uids):
                if index:
                    sleep(0.1)
                run = catalog[uid]
                browse = BrowseRun(run)
                df, images = scalar_frame(run, stream, uid, browse)
                result, params = results.get(uid, (None, {}))
                gi = hasattr(result, "summed")
                result, label_columns = with_varied(result, df) if result is not None and not gi else (result, None)
                map_info = {}
                if gi:
                    map_info = dict(
                        x=result.qxy_grid,
                        y=result.qz_grid,
                        image=result.summed.T,
                        x_label="qxy (nm⁻¹)",
                        y_label="qz (nm⁻¹)",
                    )
                elif result is not None and result.merged_qchi is not None:
                    ds = result.merged_qchi
                    map_info = dict(
                        x=ds.q.values,
                        y=ds.chi.values,
                        image=ds.intensity.transpose("chi", "q").values,
                        x_label="q (nm⁻¹)",
                        y_label="chi (deg)",
                    )
                base_df = (
                    scalars_to_dataframe(tb.fetch_scalars(run, "baseline"))
                    if "baseline" in tb.stream_names(run)
                    else None
                )
                config = tb.fetch_primary_config(run)
                fits = (
                    [
                        {**p["attrs"], "results": p["arrays"]}
                        for p in ScanCache(uid).read_peakfit_full()
                    ]
                    if result is not None
                    else []
                )
                sources = {}
                if "raw" in formats:
                    if "h5" not in formats:
                        raise ValueError("Choose HDF5 to include raw images")
                    for field, shape in images.items():
                        node = browse.detector(stream, field)

                        def source(node=node, shape=shape):
                            n = shape[0]
                            dtype = getattr(node, "dtype", None)
                            first = (
                                read_slice(node, slice(0, 1)) if dtype is None else None
                            )
                            dtype = np.dtype(first.dtype if dtype is None else dtype)
                            # Target 16 MiB blocks, or a single frame when larger.
                            block = max(
                                1,
                                min(
                                    16,
                                    (16 << 20)
                                    // max(1, math.prod(shape[1:]) * dtype.itemsize),
                                ),
                            )

                            def batches():
                                if first is not None:
                                    yield first
                                for i in range(int(first is not None), n, block):
                                    if i:
                                        sleep(0.1)
                                    yield read_slice(node, slice(i, min(i + block, n)))

                            return n, tuple(shape[1:]), dtype, batches()

                        sources[field] = source
                written_dir, written_files = export_scan(
                    out_dir=root / uid,
                    uid=uid,
                    subdir_template="",
                    basename_template=basename,
                    frame_labels=(
                        df[[key(k) for k in frame_fields]]
                        .astype(str)
                        .agg(" | ".join, axis=1)
                        .tolist()
                        if frame_fields
                        else None
                    ),
                    h5_sections=set(settings["sections"])
                    if "sections" in settings
                    else None,
                    result=None if gi else result,
                    gi_result=result if gi else None,
                    params=params,
                    primary_df=df,
                    proc_2d_cache=map_info,
                    baseline_df=base_df,
                    config_df=pd.DataFrame([config]) if config else None,
                    raw_image_source=sources,
                    peak_fits=fits,
                    peak_param=settings.get("peak_param", "area"),
                    cuts=[
                        c
                        for c in params["line_cuts"]
                        if c.get("target", "merged_qchi")
                        == ("qxy_qz" if gi else "merged_qchi")
                    ]
                    if isinstance(params.get("line_cuts"), list)
                    else None,
                    raw_metadata=plain(dict(run.metadata)),
                    formats=formats,
                    frame_label_col=label_columns,
                )
                if "csv_iq_images" in formats and result is not None and not gi:
                    written_files += single_image_files(result, df, written_dir)
                link = (settings.get("references") or {}).get(uid)
                if link:
                    written_files += background_files(result, link, (results.get(link["reference"]) or (None,))[0], written_dir)
                for filename in written_files:
                    if filename.endswith(".h5"):
                        import h5py

                        with h5py.File(written_dir / filename, "r+") as h5:
                            h5.attrs["input_stream_for_exported_scalars_and_images"] = (
                                stream
                            )
                            if result is not None:
                                held = merged_text(merged_frames(result, params))
                                h5.attrs["reduction_scope"] = (
                                    "whole UID (reducer-resolved)"
                                    + (f"; the merged curve and maps hold {held}, every image has its own curve" if held else "")
                                )
        if not any(file.is_file() for file in root.rglob("*")):
            raise ValueError("No selected export products are available for these runs")
        with ZipFile(destination, "w", ZIP_DEFLATED) as archive:
            for file in root.rglob("*"):
                if file.is_file():
                    archive.write(file, file.relative_to(root))
