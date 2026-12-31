"""Reduction adapter used by the workstation (selected at construction time).

A backend owns its result type, persistence and projection into Finch's curves,
maps and derived datasets. Only the default adapter uses smi-tiled conventions.
"""

import science
import techniques
import numpy as np
import pandas as pd
from copy import copy
from concurrent.futures import CancelledError
from smi_tiled.derived.linecuts import LineCutSpec, apply_line_cuts
from smi_tiled.derived.peakfit import PeakDef, apply_peak_fits
from smi_browser.models.cached_result import build_cached_result
from smi_browser.calibrants import load_calibrants
from smi_tiled.defaults import LOADER_DEFAULTS
from smi_tiled.integrator import geometry_cache_info, clear_geometry_cache


class SmiTiledBackend:
    name = "smi-tiled"

    reduce = staticmethod(science.reduction)
    workflow = staticmethod(techniques.reduce)
    workflow_preview = staticmethod(techniques.preview)
    workflow_profile = staticmethod(techniques.workflow_profile)
    profile = staticmethod(science.result_profile)
    @staticmethod
    def workflow_export(ds, path):
        from smi_tiled import export_dataset
        export_dataset(ds, path)

    save = staticmethod(science.cache_result)
    calibrate = staticmethod(science.calibrate)
    export = staticmethod(science.export_zip)
    geometry_cache_info = staticmethod(geometry_cache_info)
    clear_geometry_cache = staticmethod(clear_geometry_cache)

    def configuration(self):
        return dict(
            backend=self.name,
            defaults={
                "saxs_beam_delta_px": [
                    LOADER_DEFAULTS.saxs_row_delta_px,
                    LOADER_DEFAULTS.saxs_col_delta_px,
                ],
                "waxs_beam_delta_px": [
                    LOADER_DEFAULTS.waxs_row_delta_px,
                    LOADER_DEFAULTS.waxs_col_delta_px,
                ],
                "saxs_distance_delta_mm": LOADER_DEFAULTS.saxs_distance_delta_mm,
            },
            standards={k: v.options() for k, v in load_calibrants().items()},
        )

    def restore(self, uid):
        return build_cached_result(science.ScanCache(uid))

    def save_fits(self, uid, result):
        cache = science.ScanCache(uid)
        cache.clear_peakfit()
        cache.write_peakfit_dataset(result.peak_fits)

    def products(self, result, frame, params=None):
        return dict(
            **science.products(result, frame), resolved=science.from_result(result),
            merged=science.merged_text(science.merged_frames(result, params)),
        )

    def map_preview(self, result):
        if hasattr(result, "summed"):
            return dict(science.image_data(result.summed.T, result.qxy_grid, result.qz_grid), name='qxy / qz')
        ds = result.merged_qchi
        if ds is not None:
            return dict(science.image_data(
                ds.intensity.transpose("chi", "q"), ds.q.values, ds.chi.values
            ), name='q / chi')

    def curve(self, result):
        iq = getattr(result, "merged_iq", None)
        if iq is not None:
            return dict(x=iq.q.values, y=iq.I.values)

    def parts(self, result):
        """The joined curve and those of each detector, as far as they exist."""
        iq, stack = getattr(result, "merged_iq", None), getattr(result, "per_frame_iq", None)
        found = {}
        for name in ("I", "saxs_I", "waxs_I"):
            if iq is not None and name in iq and np.isfinite(iq[name].values).any():
                found[name] = dict(x=iq.q.values, y=iq[name].values)
        return dict(parts=found, images=0 if stack is None else stack.sizes["frame"])

    def merged_images(self, result):
        """The numbers of the images the joined curve and maps hold."""
        n = result.per_frame_iq.sizes["frame"]
        found = science.merged_frames(result) or {}
        return list(range(n)) if found.get("frames") is None else found["frames"]

    def raw_curves(self, result, axes, part="I", limit=48):
        """I(q) of the single images the joined curve is made of, not spliced, each named by what it is: at most
        `limit`, evenly spread."""
        stack = getattr(result, "per_frame_iq", None)
        if stack is None or part not in stack:
            return {}
        images = self.merged_images(result)
        images = images[:: -(-len(images) // limit)] if len(images) > limit else images
        labels = science.scan_axes(axes)["labels"]
        return {f"image {i + 1}" + (f": {labels[i]}" if labels[i] else ""): dict(x=stack.q.values, y=stack[part].isel(frame=i).values)
                for i in images}

    def waterfall(self, result, axes, axis=None, max_images=300, max_q=600):
        """The curves of a scan against one thing it varied (the time of a series by default), as an image and as
        offset curves: the images of the joined curve's other choices, ordered by that axis, one arm angle."""
        stack = getattr(result, "per_frame_iq", None)
        if stack is None or "I" not in stack:
            raise ValueError("This result has no per-image curves")
        n, found = stack.sizes["frame"], science.varied(axes)
        named = {a["name"]: a for a in found}
        offered = [dict(name=a["name"], label=a["label"], unit=a["unit"]) for a in found
                   if a["name"] not in ("waxs_arc", "exposure") and len(a["values"]) > 2]
        axis = axis or science.series_axis(found)
        if axis not in named:
            return dict(offered=offered, series=science.series_axis(found))
        chosen = (science.merged_frames(result) or {}).get("chosen", {})
        series = science.SCAN_AXES.TIME if axis in science.SCAN_AXES.TIME else (axis,)  # the number and the time are one series
        mask, _ = science.SCAN_AXES.merge_mask(found, {**chosen, **dict.fromkeys(series, "all")}, n)
        images = np.arange(n) if mask is None else np.flatnonzero(mask)
        arcs, note = named.get("waxs_arc"), ""
        if arcs is not None and len(set(arcs["index"][images])) > 1:
            first = arcs["index"][images[0]]
            images = images[arcs["index"][images] == first]
            note = f"WAXS arc {science.SCAN_AXES.number(arcs['values'][first], arcs['unit'])} only"
        a = named[axis]
        value = np.asarray(axes[a["column"]], dtype=float)[images]
        order = np.argsort(value, kind="stable")
        images, value = images[order], value[order]
        step = -(-len(images) // max_images)
        images, value = images[::step], value[::step]
        unit, scale = a["unit"], 1.0
        if axis == "elapsed" and np.ptp(value) > 600:
            unit, scale = "min", 1 / 60
        z = stack.I.isel(frame=images).values[:, ::-(-stack.sizes["q"] // max_q)]
        return dict(axis=axis, label=a["label"], unit=unit, x=value * scale, q=stack.q.values[::-(-stack.sizes["q"] // max_q)], z=z,
                    images=[int(i) for i in images], offered=offered, series=science.series_axis(found), note=note)

    def at_energies(self, result, axes, energies):
        """The image taken nearest to each energy, once each, with the energy it really had."""
        stack = getattr(result, "per_frame_iq", None)
        key = next((k for k in ("energy_ev", "energy_energy", "energy") if k in axes), None)
        if stack is None or "I" not in stack or key is None:
            return []
        measured = axes[key].values.astype(float)
        frames = dict.fromkeys(int(np.nanargmin(abs(measured - e))) for e in energies if np.isfinite(measured).any())
        return [dict(energy=measured[i], x=stack.q.values, y=stack.I.isel(frame=i).values) for i in frames]

    def axes(self, result, run, uid):
        stack = getattr(result, "per_frame_iq", None)
        if stack is None:
            return pd.DataFrame()
        n = stack.sizes["frame"]
        bundled = {
            ("frame" if k == "recorded_frame" else k): v.values for k, v in stack.data_vars.items() if v.dims == ("frame",)
        }
        axes = science.derive_virtual_columns(pd.DataFrame(bundled, index=range(n)))
        index = "frame" not in axes  # the number of the image, unless the scan recorded one
        if "primary" in science.tb.stream_names(run):
            frame, _ = science.scalar_frame(run, "primary", uid)
            if len(frame) == n:
                for k in frame:
                    if k not in axes:
                        axes[k] = frame[k]
                index = index and frame.attrs.get("frame_is_index", True)
        if "frame" not in axes:
            axes["frame"] = stack.frame.values
        found = axes.select_dtypes(include="number")
        found.attrs["frame_is_index"] = index
        return found

    def frame_iq(self, result, index):
        stack = getattr(result, "per_frame_iq", None)
        if stack is None or "I" not in stack:
            raise ValueError("This result has no per-frame radial curves")
        if not 0 <= index < stack.sizes["frame"]:
            raise ValueError("Image outside this scan")
        a = stack.attrs
        keys = ("saxs_beam_center_row_px", "saxs_beam_center_col_px", "saxs_sdd_mm", "saxs_wavelength_angstrom")
        saxs = dict(zip(("row", "col", "sdd_mm", "wavelength_angstrom"), (float(a[k]) for k in keys))) if all(a.get(k) is not None for k in keys) else None
        # Row is counted from the top of the detector, as the reduction counts it; pixels are 0.172 mm.
        return dict(q=stack.q.values, intensity=stack.I.isel(frame=index).values, index=index, total=stack.sizes["frame"],
                    geometry=dict(saxs=saxs, pixel_mm=0.172))

    def frame_curves(self, result, axes, offset, limit, step=1):
        stack = getattr(result, "per_frame_iq", None)
        if stack is None or "I" not in stack:
            raise ValueError("This result has no per-frame radial curves")
        total = stack.sizes["frame"]
        indices = list(range(offset, total, step))[:limit]
        page = stack.isel(frame=indices)
        labels = science.scan_axes(axes)["labels"]
        return dict(
            total=total,
            indices=indices,
            q=page.q.values,
            intensities=page.I.transpose("frame", "q").values,
            axes=axes.iloc[indices].to_dict("list"),
            labels=[labels[i] for i in indices],
        )

    def analyze(self, uid, result, settings, cancel, progress):
        updated = copy(result)
        if "peak_fits" in settings:
            if getattr(result, "per_frame_iq", None) is None:
                raise ValueError("Peak fitting requires per-frame I(q)")
            peaks = [PeakDef(**p) for p in settings["peak_fits"]]
            if (
                not peaks
                or len({p.name for p in peaks}) != len(peaks)
                or any(p.q_max <= p.q_min for p in peaks)
            ):
                raise ValueError("Supply distinct peak names and increasing q bounds")
            apply_peak_fits(
                updated,
                peaks,
                cancel=cancel,
                progress=lambda i, n: progress("Peak fits", i, n),
            )
        if "line_cuts" in settings:
            cuts = [LineCutSpec(**c) for c in settings["line_cuts"]]
            object.__setattr__(updated, "line_cuts", None)
            apply_line_cuts(updated, cuts)
            if cuts and len(updated.line_cuts or {}) != len(cuts):
                raise ValueError(
                    "Some cuts have duplicate names or no corresponding map"
                )
        if cancel.is_set():
            raise CancelledError()
        return updated
