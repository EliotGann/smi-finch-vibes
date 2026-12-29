"""Checks a scan drafted on the Experiment page and shows its queue item. No worker connection."""

from dataclasses import asdict
import math
from typing import Literal

from pydantic import BaseModel, Field

from . import q_range, scan_model
from .q_range import waxs_center_allowed
from .scan_model import KINDS, Axis


class Coverage(BaseModel):
    q: Literal['both', 'saxs', 'waxs'] = 'both'
    energy_ev: float = Field(13500, ge=2000, le=25000)
    saxs_distance_m: float = Field(5, ge=1.6, le=9.3)
    waxs_start_deg: float = Field(0, ge=-20, le=70)
    waxs_end_deg: float = Field(20, ge=-20, le=70)
    waxs_tiled: bool = False


def coverage(settings: Coverage):
    s = settings
    return dict(rows=q_range.coverage(s.q, s.energy_ev, s.saxs_distance_m, s.waxs_start_deg, s.waxs_end_deg, s.waxs_tiled),
                waxs_half_width=q_range.waxs_half_width())


def catalog():
    return {name: dict(label=kind.label, description=kind.description, fields=[asdict(f) for f in kind.fields],
                       defaults=kind.defaults()) for name, kind in KINDS.items()}


class Draft(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    project: str = Field('', max_length=2000)
    scan_name: str = Field('', max_length=128)
    geometry: Literal['transmission', 'reflection'] = 'transmission'
    q: Literal['both', 'saxs', 'waxs'] = 'both'
    exposure: float = Field(gt=0, allow_inf_nan=False)
    heater: Literal['linkam', 'lakeshore'] = 'linkam'
    axes: list[dict] = Field(max_length=24)
    md: dict[str, str] = Field(default_factory=dict)
    align: str = ''
    align_angle: float = Field(0.1, allow_inf_nan=False)


def numbers(values):
    if not isinstance(values, list) or len(values) > 10000 or not all(
        type(x) in (int, float) and math.isfinite(x) for x in values
    ):
        raise ValueError('Use at most 10,000 finite numeric points per axis.')
    return values


def parse_axis(row):
    kind = row['type']
    if kind not in KINDS:
        raise ValueError('Unknown scan axis')
    params = row['params']
    clean = {}
    for field in KINDS[kind].fields:
        value = params.get(field.key, field.default)
        if field.kind == 'floatlist':
            numbers(value)
        elif field.kind in ('float', 'int'):
            numbers([value])
            if value < 0 or (field.kind == 'int' and not float(value).is_integer()):
                raise ValueError(f'Invalid {field.label}')
        elif field.kind == 'text' and (not isinstance(value, str) or not value.strip()):
            raise ValueError(f'Enter {field.label}')
        elif field.kind == 'bool' and not isinstance(value, bool):
            raise ValueError(f'Invalid {field.label}')
        clean[field.key] = value
    if kind == 'energy':
        grid = params['grid']
        bounds, steps = numbers(grid['boundaries']), numbers(grid['steps'])
        if (not steps or len(bounds) != len(steps) + 1 or
            any(b <= a or step <= 0 for a, b, step in zip(bounds, bounds[1:], steps)) or
            sum(math.ceil((b-a)/step) for a, b, step in zip(bounds, bounds[1:], steps)) > 10000):
            raise ValueError('Use increasing energy boundaries, one positive step per interval and at most 10,000 points.')
        clean['grid'] = dict(boundaries=bounds, steps=steps)
    if kind in ('energy','temperature'):
        clean['updown'] = params.get('updown') is True
    if clean.get('values') == [] or (kind == 'time' and clean['n_frames'] < 1) or (
        kind == 'spatial' and not (clean['x'] or clean['y'])
    ):
        raise ValueError('Each axis needs at least one point.')
    if clean.get('device') == 'waxs.arc' and not all(map(waxs_center_allowed, clean['values'])):
        raise ValueError('WAXS arc centers from 10° through 14° are excluded.')
    return Axis(kind, clean)


def preview(draft: Draft):
    axes = [parse_axis(row) for row in draft.axes]
    if draft.align and draft.align not in scan_model.ALIGNMENT_ROUTINES:
        raise ValueError('Unknown alignment routine')
    context = {}  # names the worker resolves to its own devices
    for axis, row in zip(axes, draft.axes):
        if axis.type == 'spatial':
            stage = axis.params['motor_object']
            context.update(piezo_x=stage + '.x', piezo_y=stage + '.y')
        if axis.type in ('potential', 'rh'):
            binding = row.get('binding', '').strip()
            if not binding:
                raise ValueError(f'Enter the worker setter name for {axis.type}.')
            context['set_' + axis.type] = binding
        if axis.params.get('flux_reseek'):
            context['flux_signal'] = 'xbpm2.sumX'
    item = scan_model.queue_item(
        name=draft.name, geometry=draft.geometry, q=draft.q, exposure=draft.exposure, axes=axes, project=draft.project,
        title=draft.scan_name, md=draft.md, align=draft.align, align_angle=draft.align_angle, context=context)
    for axis, wire in zip(axes, item['args'][0]['axes']):
        if axis.type == 'temperature':
            wire['heater'] = draft.heater
    return dict(item=item, events=scan_model.events(axes), warnings=scan_model.order_warnings(axes))
