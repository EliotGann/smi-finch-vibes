"""Checks a scan drafted on the Experiment page and shows its queue item. No worker connection."""

import copy
from dataclasses import asdict
import math
from typing import Annotated, Literal

import numpy
from pydantic import BaseModel, Field

from . import night, q_range, scan_model
from .q_range import waxs_center_allowed
from .samples import Columns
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
    md: dict[str, str | Columns] = Field(default_factory=dict)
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
            sum(math.ceil((b-a)/step) for a, b, step in zip(bounds, bounds[1:], steps)) >= 10000):
            raise ValueError('Use increasing energy boundaries, one positive step per interval and at most 10,000 points.')
        clean['grid'] = dict(boundaries=bounds, steps=steps)
    if kind in ('energy','temperature'):
        clean['updown'] = params.get('updown') is True
    if clean.get('values') == [] or (kind == 'time' and clean['n_frames'] < 1) or (
        kind == 'spatial' and not (clean['x'] or clean['y'])
    ):
        raise ValueError('Each axis needs at least one point.')
    if clean.get('device') in ('waxs.arc', 'waxs') and not all(map(waxs_center_allowed, clean['values'])):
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


class Energies(Axis):
    """The energies themselves, in the order to visit them. Inside another change every other pass runs back."""

    def __init__(self, values, snake=False):
        super().__init__('energy', dict(settle=SETTLE, values=list(values), **({'snake': True} if snake else {})))

    @property
    def points(self):
        return self.params['values']


class Grid2D(Axis):
    """A line or grid of piezo positions around `center`; the offsets are recorded and named."""

    def __init__(self, xs, ys, center):
        super().__init__('spatial', dict(x=[center[0] + v for v in xs] if xs else [], y=[center[1] + v for v in ys] if ys else [], snake=True))
        self.center = center

    def wire(self):
        return dict(super().wire(), center=list(self.center))


def go_to(xy):
    """Queue item for piezo X and Y in one move; the worker's `mv` takes a single axis."""
    return dict(item_type='plan', name='move_stages', args=[dict(piezo_x=xy[0], piezo_y=xy[1])])


def spread(count, width, height):
    """`count` spots over the whole area, column by column and back, as far from each other as they can be; and that distance."""
    def gap(nx):
        ny = math.ceil(count / nx)
        return min(width / (nx - 1) if nx > 1 else math.inf, height / (ny - 1) if ny > 1 else math.inf)
    nx = max(range(1, count + 1), key=lambda n: (gap(n), -n))
    ny = math.ceil(count / nx)
    if count < 2 or not gap(nx) > 0:
        raise ValueError('Enter a width or a height above 0 for the spots')

    def at(i):
        column, row = divmod(i, ny)
        row = ny - 1 - row if column % 2 else row
        return (round(column * width / (nx - 1) - width / 2, 2) if nx > 1 else 0.0,
                round(row * height / (ny - 1) - height / 2, 2) if ny > 1 else 0.0)
    return [at(i) for i in range(count)], gap(nx)


Finite = Annotated[float, Field(allow_inf_nan=False)]
Micrometres = Annotated[float, Field(ge=0, le=60000)]


class Pattern(BaseModel):
    """A line or grid around each sample position."""
    width: Micrometres = 0
    height: Micrometres = 0
    nx: int = Field(1, ge=1, le=1000)
    ny: int = Field(1, ge=1, le=1000)
    start: Literal['middle', 'up', 'down'] = 'middle'  # the saved position is the middle, or the first point towards larger or smaller values

    def axis(self, center):
        def across(size, n):
            first, way = dict(middle=(-size / 2, 1), up=(0, 1), down=(0, -1))[self.start]
            return [round(first + way * size * i / (n - 1), 2) for i in range(n)] if n > 1 and size else []
        xs, ys = across(self.width, self.nx), across(self.height, self.ny)
        if not xs and not ys:
            raise ValueError('Enter at least 2 positions and a size above 0')
        return Grid2D(xs, ys, center)


class Place(BaseModel):
    id: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,128}$')
    holder_id: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,128}$')
    updated: float = Field(allow_inf_nan=False)
    name: str = Field(min_length=1, max_length=128)
    project: str = Field('', max_length=2000)
    owner: str = Field('', max_length=128)  # whose sample it is: a group or a person
    metadata: Columns = {}
    at: tuple[float, float] | None = None  # saved piezo X and Y
    exposure: float | None = Field(None, gt=0, le=3600, allow_inf_nan=False)  # its own, instead of the one for all
    pattern: Pattern | None = None  # likewise, where positions are asked for
    offset: tuple[Finite, Finite] = (0, 0)  # µm beside its saved position, on top of the one for all
    turn: Finite = Field(0, ge=-180, le=180)  # the stage angle at which it faces the beam, added to a rotation

    def md(self):
        return dict(sample_id=self.id, holder_id=self.holder_id, **({'owner': self.owner} if self.owner else {}), **({'planned_at': list(self.at)} if self.at else {}), **({'sample_metadata': self.metadata} if self.metadata else {}))


class Grid(BaseModel):
    boundaries: list[float] = Field(min_length=2, max_length=12)
    steps: list[float] = Field(min_length=1, max_length=11)


class Rotation(BaseModel):
    """Huber phi from one angle to another, with an image at `reference` before and after if there is one."""
    start: Finite = Field(ge=-180, le=360)
    stop: Finite = Field(ge=-180, le=360)
    step: float = Field(gt=0, le=180)
    reference: Finite | None = Field(None, ge=-180, le=360)

    def angles(self):
        count = math.floor(abs(self.stop - self.start) / self.step + 1e-6) + 1
        if count > 3601:
            raise ValueError(f'That is {count} rotation angles. Use at most 3601')
        way = math.copysign(self.step, self.stop - self.start)
        found = [round(self.start + i * way, 4) for i in range(count)]
        return found if self.reference is None else [self.reference, *found, self.reference]


class Series(BaseModel):
    count: int = Field(ge=2, le=20000)
    every: float = Field(0, ge=0, le=86400)  # seconds from one image to the next; 0 is as fast as possible


class Alignment(BaseModel):
    routine: Literal['alignment_gisaxs', 'quickalign_gisaxs', 'alignement_gisaxs_doblestack', 'alignement_gisaxs_hex'] = 'alignment_gisaxs'
    angle: float = Field(0.15, ge=0.02, le=2)
    when: Literal['once', 'missing', 'temperature'] = 'once'  # missing: only samples without a good alignment
    go_on: bool = True
    together: bool = True  # all films of a round one after the other, before anything is measured


class Part(BaseModel):
    """One piece of a file name of one's own: something recorded, or a fixed text."""
    part: Literal['energy', 'arc', 'distance', 'temperature', 'phi', 'incidence', 'x', 'y', 'number', 'time', 'exposure', 'text']
    label: str | None = Field(None, max_length=20, pattern=r'^[A-Za-z0-9_.+-]*$')
    digits: int | None = Field(None, ge=0, le=5)

    def wire(self):
        return self.label or '' if self.part == 'text' else self.model_dump(exclude_none=True)


class Measurement(BaseModel):
    """What to do at each listed sample or at the present position: one image, or any combination of changes."""
    samples: list[Place] = Field(max_length=400)
    here: str = Field('', max_length=128)
    suffix: str = Field('', max_length=60, pattern=r'^[A-Za-z0-9_.+-]*$')  # added to every name
    condition: str = Field('', max_length=200)  # kept with the data
    name_parts: list[Part] | None = Field(None, max_length=20)  # instead of the usual file name
    wait: Literal['no', 'start', 'each'] = 'no'  # for somebody to press Go
    wait_for: str = Field('', max_length=200)
    q: Literal['both', 'saxs', 'waxs'] = 'both'
    exposure: float = Field(gt=0, le=3600, allow_inf_nan=False)
    exposures: list[Annotated[float, Field(gt=0, le=3600, allow_inf_nan=False)]] = Field([], max_length=100)  # one for each value of `exposures_of`
    exposures_of: Literal['arc', 'incidence'] = 'arc'
    arc: list[float] = Field([], max_length=50)
    saxs_from: float = Field(15, ge=-20, le=90)  # degrees of the arc below which SAXS is left out, where every angle is a round of its own
    pictures: bool = False  # a camera picture of each sample when it is first visited
    arc_last: bool = False  # all samples at one arc angle before the arc moves
    incidence: list[Annotated[float, Field(ge=-5, le=20)]] = Field([], max_length=100)
    align: Alignment | None = None
    rotation: Rotation | None = None
    energy: Grid | None = None
    energy_back: bool = True
    energy_order: Literal['alternate', 'same'] = 'alternate'
    energy_repeat: bool = False  # each scan again backwards
    pattern: Pattern | None = None
    series: Series | None = None
    spots: tuple[Micrometres, Micrometres] | None = None  # width and height over which every image gets its own spot
    background: tuple[Finite, Finite] | None = None  # the same again this far beside each sample, µm
    temperatures: list[float] = Field([], max_length=200)  # °C; all samples at one before the next
    heater: Literal['linkam', 'lakeshore'] = 'linkam'
    heater_off: bool = False  # after the last temperature
    soaks: list[Annotated[float, Field(ge=0, le=86400)]] | None = Field(None, max_length=200)  # one for each temperature, instead of `soak`
    offset: tuple[Finite, Finite] = (0, 0)  # µm by which this measurement is beside every saved position
    creep: tuple[Finite, Finite] = (0, 0)  # µm by which several positions move on at every temperature
    soak: float = Field(60, ge=0, le=86400, allow_inf_nan=False)  # seconds to wait once the heater has got there
    open_shutter: bool = False
    close_shutter: bool = False
    important: list[str] = Field([], max_length=400)  # samples to measure first, wherever their bars are
    bars_order: list[str] = Field([], max_length=100)  # holder IDs in the order to visit them
    check_first: bool = False  # stop at the first sample of each bar, to see on the camera that it is the right bar
    check_timeout: int = Field(0, ge=0, le=86400)  # seconds after which that wait ends by itself, if the worker's wait_for_go can


X, Y = 'sample_piezo_x', 'sample_piezo_y'
HOT = 300  # °C, above which the plan asks to check stage and samples
SETTLE = 2.0  # seconds the worker waits after each change of energy
MAX_IMAGES, MAX_SCANS, LONG = 20000, 3000, 12 * 3600  # images of one scan, scans of one batch, seconds before the plan remarks on it
CLEAR = 15  # degrees of the WAXS arc from which SAXS sees everything
ALIGNING = 90  # seconds, roughly, for one surface alignment


def few(values, unit):
    """Up to five values as they are, more as a range with their number."""
    return ', '.join(f'{v:g}{unit}' for v in values) if len(values) < 6 else f'{len(values)} from {values[0]:g} to {values[-1]:g}{unit}'


def own_settings(m, place):
    """The measurement as this sample wants it, from the columns of its list."""
    change = {}
    if place and m.pattern and place.pattern:
        change['pattern'] = place.pattern
    if place and m.rotation and place.turn:
        change['rotation'] = m.rotation.model_copy(update={k: v + place.turn for k, v in (
            ('start', m.rotation.start), ('stop', m.rotation.stop), ('reference', m.rotation.reference)) if v is not None})
    return m.model_copy(update=change) if change else m


def axes_of(m, energies, arc, center, shift=(0, 0), exposure=None):
    """The changes inside one scan, slowest first, and what each is called in the plan."""
    found = []
    if arc:
        found.append((Axis('motor', dict(name='arc', device='waxs.arc', values=arc, speed=scan_model.SLOW)), f'WAXS arc {few(arc, "°")}'))
    if m.rotation:
        angles = m.rotation.angles()
        words = f'rotation {m.rotation.start:g}° to {m.rotation.stop:g}° every {m.rotation.step:g}°'
        if m.rotation.reference is not None:
            words += f', and {m.rotation.reference:g}° before and after'
        found.append((Axis('motor', dict(name='phi', device='stage.phi', values=angles, speed=scan_model.SLOW)), words))
    if energies:
        found.append((Energies(energies, snake=bool(found)), f'{len(energies)} energies from {energies[0]:g} to {energies[-1]:g} eV'))
    if m.incidence:
        found.append((Axis('incidence', dict(values=list(m.incidence))), f'incidence {few(m.incidence, "°")}'))
    at = None if center is None else (center[0] + shift[0], center[1] + shift[1])
    if m.pattern:
        axis = m.pattern.axis(at)
        found.append((axis, f'{max(1, len(axis.params["x"]))} × {max(1, len(axis.params["y"]))} positions'))
    elif center is not None and not m.spots:  # beside the saved position, where going to the sample does not lead
        found.append((Grid2D([shift[0]], [] if m.incidence else [shift[1]], center), ''))
    if m.series:
        found.append((Axis('time', dict(n_frames=m.series.count, period=0, every=m.series.every)),
                      f'{m.series.count} times' + (f', one every {m.series.every:g} s' if m.series.every else '')))
    return [a for a, _ in found], [w for _, w in found if w]


def follow(items, samples):
    """Waiting queue items with the present version and position of their samples: all items, the first changed one, how many scans changed.

    `samples` is {id: (holder, version, (x, y) or None)}. A sample that is gone or on another holder is left as it is, and refused.
    """
    out, first, scans = [], None, 0
    for i, item in enumerate(items):
        new = copy.deepcopy({k: item[k] for k in ('item_type', 'name', 'args', 'kwargs', 'meta') if k in item})
        args = new.get('args') or []
        if new.get('name') == 'align_samples' and len(args) > 1:
            for film in args[1]:
                holder, version, _ = samples.get(film[0], (None, None, None))
                if holder == args[0] and version != film[1]:
                    film[1] = version
                    first = i if first is None else first
        elif new.get('name') in ('load_sample', 'align_sample') and len(args) > 2:
            holder, version, _ = samples.get(args[1], (None, None, None))
            if holder == args[0] and version != args[2]:
                args[2] = version
                first = i if first is None else first
        elif new.get('name') == 'acquire_from_spec' and args and isinstance(args[0], dict):
            md = args[0].get('md') or {}
            planned, at = md.get('planned_at'), samples.get(md.get('sample_id'), (None, None, None))[2]
            if planned and at and max(abs(a - b) for a, b in zip(planned, at)) > 0.001:
                step = [b - a for a, b in zip(planned, at)]
                for part in [*(args[0].get('axes') or []), args[0].get('spots') or {}]:
                    if 'center' in part:
                        part['center'] = [round(c + d, 4) for c, d in zip(part['center'], step)]
                        if part.get('type') == 'spatial':
                            part.update({k: [round(v + d, 4) for v in part[k]] for k, d in zip('xy', step) if k in part})
                md['planned_at'] = list(at)
                scans += 1
                first = i if first is None else first
        elif new.get('name') in ('scan', 'grid_scan'):  # quick scans of listed samples
            md = (new.get('kwargs') or {}).get('md') or {}
            planned, at = md.get('planned_at'), samples.get(md.get('sample_id'), (None, None, None))[2]
            if planned and at and max(abs(a - b) for a, b in zip(planned, at)) > 0.001:
                for n, name in enumerate(args):
                    if name in (X, Y):
                        step = at[(X, Y).index(name)] - planned[(X, Y).index(name)]
                        args[n + 1:n + 3] = [args[n + 1] + step, args[n + 2] + step]
                md['planned_at'] = list(at)
                scans += 1
                first = i if first is None else first
        out.append(new)
    return out, first, scans


def used_places(items):
    """Piezo X and Y of every image that these queue items take, by sample. Items without a listed sample are left out."""
    found = {}
    for item in items:
        try:
            spec = item['args'][0]
            if spec.get('if_aligned') and 'result' in item and not (item['result'].get('run_uids') or item['result'].get('scan_ids')):
                continue  # left out
            sample = spec['md']['sample_id']
            spots, grid = spec.get('spots'), next((a for a in spec['axes'] if a['type'] == 'spatial'), None)
            if spots:
                places = [(spots['center'][0] + x, spots['center'][1] + y) for x, y in zip(spots['x'], spots.get('y') or [0] * len(spots['x']))]
            elif grid:
                cx, cy = grid.get('center') or (0, 0)
                places = [(x, y) for x in grid.get('x') or [cx] for y in grid.get('y') or [cy]]
            else:
                continue
            found.setdefault(sample, []).extend(places)
        except (KeyError, IndexError, TypeError, AttributeError):
            continue  # not one of these measurements
    return found


def untouched(spots, used, gap, m):
    """The small shift, up to one distance between spots, that keeps the farthest from places used before; and how far that is."""
    if not used or not math.isfinite(gap) or gap <= 0:
        return (0, 0), None
    used, spots = numpy.array(used)[-5000:], numpy.array(spots)
    wide, high = m.spots[0] > 0, m.spots[1] > 0
    steps = [i / 8 * gap for i in range(8)]
    def distance(shift):
        near = min(numpy.hypot(*(used - s - shift).T).min() for s in spots[:: max(1, len(spots) // 400)])
        return float(near)
    options = [(dx if wide else 0, dy if high else 0) for dx in (steps if wide else [0]) for dy in (steps if high else [0])]
    if distance(options[0]) >= gap * 0.99:
        return (0, 0), None
    best = max(options, key=lambda s: (round(distance(s), 3), -abs(s[0]) - abs(s[1])))
    return best, distance(best)


def example_name(spec, energy, distance=None):
    """How the first image will be called, as smi-plans and the beamline build it, without an unknown detector distance."""
    first = {a.get('name') if a['type'] == 'motor' else a['type']: a for a in spec['axes']}
    found = {k: first[k]['values'][0] for k in ('energy', 'arc', 'temperature', 'phi', 'incidence') if k in first}
    found = {**({'energy': energy} if energy is not None else {}), **({'distance': distance} if distance else {}), **found}
    timed = next((a['exposures'][0] for a in spec['axes'] if a.get('exposures')), None)
    found['exposure'] = spec.get('exposure_s') if timed is None else timed
    if 'spatial' in first:
        found.update({k: first['spatial'][k][0] - first['spatial']['center'][i] for i, k in enumerate('xy') if first['spatial'].get(k)})
    if 'time' in first:
        found.update(number=0, time=0)
    usual = spec.get('name_tokens') is None
    parts = [dict(part=k) for k in ('energy', 'arc', *(['distance'] if distance else []), 'temperature', 'phi', 'incidence', 'x', 'y', 'number', 'time')
             if k in found and (k != 'arc' or 'arc' in first)] + ([dict(part='exposure')] if timed is not None else []) if usual else spec['name_tokens']
    shown = []
    for part in parts:
        if isinstance(part, str):
            shown.append(part)
        elif part['part'] in found or part['part'] in ('energy', 'arc', 'distance'):
            label, how, unit = NAMING[part['part']]
            how = f".{part['digits']}f" if part.get('digits') is not None else how
            value = found.get(part['part'])
            shown.append(part.get('label', label) + ('…' if value is None else f'{value:{how}}') + unit)
        else:
            raise ValueError(f"The file name cannot show the {part['part']}, because this scan does not have it")
    if not usual:
        varied = {'time' if a['type'] == 'time' else a.get('name') if a['type'] == 'motor' else a['type'] for a in spec['axes']
                  if len(a.get('values') or []) > 1 or a['type'] == 'time' or any(len(a.get(k) or []) > 1 for k in 'xy')}
        named = {p['part'] for p in parts if isinstance(p, dict)}
        named |= {'time'} if 'number' in named else set()
        place = next((a for a in spec['axes'] if a['type'] == 'spatial'), {})
        named |= {'spatial'} if all(k in named for k in 'xy' if len(place.get(k) or []) > 1) else set()
        if varied - named:
            shown.append('n00001')
    return '_'.join(t for t in [spec['name'], *shown] if t)


# As smi-plans writes them: label, digits, unit.
NAMING = dict(energy=('', '.2f', 'eV'), arc=('wa', '04.1f', ''), distance=('sdd', '.1f', 'mm'), temperature=('', '.1f', 'C'), phi=('phi', '.2f', ''),
              incidence=('ai', '.3f', ''), x=('x', '.0f', ''), y=('y', '.0f', ''), number=('n', '05.0f', ''), time=('t', '.1f', 's'), exposure=('', 'g', 's'))

def measure(m: Measurement, reach_um, proposals=None, active=None, energy_now=None, home=None, aligned=(), phi_now=None, limits=None, used=None, batch=False):
    """Queue items for the whole batch, and the same in words. Each sample's data goes to its own proposal.

    `aligned` are the samples that have a good alignment already. With `batch` the worker can align several in one go.
    """
    proposals, first = proposals or {}, active
    if bool(m.samples) == bool(m.here.strip()):
        raise ValueError('Choose bookmarked samples, or a name for the present position')
    if m.arc and m.q == 'saxs':
        raise ValueError('Arc angles need the WAXS detector')
    numbers(m.arc)
    if not all(map(waxs_center_allowed, m.arc)):
        raise ValueError('The beamstop cannot protect the detector from 10° through 14°. Choose other arc angles.')
    if m.here and (m.incidence or m.align or m.background or any(m.offset)):
        raise ValueError('Incidence angles, alignment, backgrounds and shifts need samples from the list')
    if m.pattern and m.spots:
        raise ValueError('Choose either several positions or a new spot for every image, not both')
    if m.rotation and phi_now is None:
        raise ValueError('The rotation angle of the stage cannot be read, so it could not return')
    grid = m.energy and dict(boundaries=m.energy.boundaries, steps=m.energy.steps)
    energies = parse_axis(dict(type='energy', params=dict(grid=grid, settle=SETTLE))).points if grid else []
    if len(energies) > 500:
        raise ValueError(f'That is {len(energies)} energies for each sample. Use at most 500')
    temps = numbers(m.temperatures)
    if not all(-196 <= t <= 600 for t in temps) or any(a == b for a, b in zip(temps, temps[1:])):
        raise ValueError('Use temperatures between -196 and 600 °C, each different from the one before')
    soaks = m.soaks if m.soaks is not None else [m.soak] * len(temps)
    if len(soaks) != len(temps):
        raise ValueError('Give a waiting time for each temperature')
    film = bool(m.incidence)
    if film and ((m.spots and m.spots[1]) or m.creep[1] or m.offset[1] or (m.background and m.background[1]) or any(p.offset[1] for p in m.samples)
                 or any(p.height and p.ny > 1 for p in (m.pattern, *(s.pattern for s in m.samples)) if p)):
        raise ValueError('At grazing incidence the height of the surface is Y, so spots, positions and offsets can only go along X')
    timed = dict(zip(m.arc if m.exposures_of == 'arc' else m.incidence, m.exposures))
    if m.exposures and len(m.exposures) != len(m.arc if m.exposures_of == 'arc' else m.incidence):
        raise ValueError(f'Give one exposure time for each {"WAXS" if m.exposures_of == "arc" else "incidence"} angle')
    if m.exposures and m.pattern and m.series:
        raise ValueError('An exposure for each angle does not go with several positions and a time series together')
    placed = m.pattern or m.spots or m.background or any(m.offset) or any(any(p.offset) for p in m.samples)
    if placed and any(at is None for at in ([p.at for p in m.samples] or [home])):
        raise ValueError('The position is not known, so the spots cannot be placed around it')
    late = m.arc if m.arc_last and m.samples else None
    trial, words = axes_of(m, energies, [] if late else m.arc, (0, 0) if placed else None)
    each = math.prod(a.count for a in trial)
    if each > MAX_IMAGES:
        raise ValueError(f'That is {each} images at each sample. Use at most {MAX_IMAGES}')
    # Each temperature, arc angle and pass back gets its own share of the spots, or nothing would be fresh from the second one on.
    ways = 2 if energies and m.energy_repeat else 1
    total = each * ways * (len(temps) or 1) * (len(late) if late else 1)
    if m.spots and total > MAX_IMAGES:
        raise ValueError(f'That needs {total} spots on each sample. Use at most {MAX_IMAGES}')
    offsets, apart = spread(total, *m.spots) if m.spots and total > 1 else ([(0, 0)] if m.spots else None, 0)
    # Slowest first: all samples at one temperature, then at one arc angle if asked, and every other round backwards,
    # which saves moves. The first scan at a temperature sets it and waits.
    share = {}  # how often a sample was visited, for its next share of the spots
    rounds = [(k, t, a) for k, t in enumerate(temps or [None]) for a in ((late[::-1] if k % 2 else late) if late else [None])]
    visits = [(k, t, a, place, j == 0 and (r == 0 or rounds[r - 1][0] != k)) for r, (k, t, a) in enumerate(rounds)
              for j, place in enumerate((m.samples[::-1] if r % 2 else m.samples) or [None])]
    scans = len(visits) * ways * (2 if m.background else 1)
    if scans > MAX_SCANS:
        raise ValueError(f'That is {scans} scans. Use at most {MAX_SCANS}')
    items, steps, warnings, notes, tried = [], [], [], [], set()
    moved, avoided, seen = {}, [], set()
    if m.open_shutter:
        items.append(dict(item_type='plan', name='shopen'))
        steps.append('Open the photon shutter')

    def wait():
        items.append(dict(item_type='plan', name='wait_for_go', args=[m.wait_for.strip()]))
        steps.append('Wait until somebody presses Go' + (f': {m.wait_for.strip()}' if m.wait_for.strip() else ''))
    detectors = dict(both='SAXS and WAXS', saxs='SAXS', waxs='WAXS')[m.q]
    seconds, images, last, aligning = 0, 0, None, 0

    def visit(place, align=False, heat=()):
        nonlocal active
        own = proposals.get(place.id)
        args = [place.holder_id, place.id, place.updated, reach_um]
        items.append(dict(item_type='plan', name='align_sample', args=[*args, m.align.routine, m.align.angle, own or '', m.align.go_on, not m.arc, *heat]) if align else
                     dict(item_type='plan', name='load_sample', args=[*args, *([own] if own else [])]))
        if own and own != active:
            steps.append(f'Switch new data to {own}')
            active = own

    for i, (warm, temperature, at_arc, place, leads) in enumerate(visits):
        name = (place.name if place else m.here.strip()) + m.suffix
        # Every other sample runs the series backwards, which saves an arc move between samples.
        arc = [at_arc] if late else m.arc[::-1] if i % 2 else m.arc
        mine = own_settings(m, place)
        shadowed = late and m.q == 'both' and at_arc < m.saxs_from  # the WAXS detector would be in front of the other
        heated = False
        turn = share[place and place.id] = share.get(place and place.id, -1) + 1
        exposure = place and place.exposure or m.exposure
        each_time = timed if not (place and place.exposure) else {}  # a time of its own counts for all its images
        if late and m.exposures_of == 'arc' and each_time:
            exposure, each_time = each_time[at_arc], {}
        if leads and m.align and m.align.together and batch and (temperature is None or not i or m.align.when == 'temperature'):
            films = [p for p in m.samples if not (m.align.when == 'missing' and p.id in aligned)
                     and (p.id, warm if m.align.when == 'temperature' else 0) not in tried]
            if len(films) > 1:
                hot = (temperature, soaks[warm], *([m.heater] if m.heater != 'linkam' else [])) if temperature is not None else ()
                items.append(dict(item_type='plan', name='align_samples', args=[
                    films[0].holder_id, [[p.id, p.updated, proposals.get(p.id) or ''] for p in films], reach_um, m.align.routine, m.align.angle, m.align.go_on, not m.arc, *hot]))
                steps.append((f'Heat to {temperature:g} °C and wait {soaks[warm]:g} s once it is there. ' if hot else '') + f'Align {len(films)} samples, one after the other')
                tried.update((p.id, warm if m.align.when == 'temperature' else 0) for p in films)
                seconds += ALIGNING * len(films)
                aligning += ALIGNING * len(films)
                active = proposals.get(films[-1].id) or active
                heated = bool(hot)
        # As with the arc, every other energy scan goes back down, and nothing waits for the return.
        down = bool(i % 2) and m.energy_order == 'alternate' and not m.energy_repeat
        passes = [(back, shift) for shift in ((0, 0), m.background) if shift is not None
                  for back in ([down, not down] if energies and m.energy_repeat else [down])]
        for n, (back, shift) in enumerate(passes):
            again, beside = m.energy_repeat and back, shift != (0, 0)
            attempt = place and m.align and (place.id, warm if m.align.when == 'temperature' else 0)
            heats = False
            aligns = bool(attempt and not n and attempt not in tried and not (m.align.when == 'missing' and place.id in aligned))
            # The incidence angle counts from where the sample was aligned, so every scan starts by going there.
            if place and (not n or m.incidence):
                # At a new temperature the alignment waits for it, since the film moves with the heat.
                heats = aligns and temperature is not None and leads
                visit(place, aligns, (temperature, soaks[warm], *([m.heater] if m.heater != 'linkam' else [])) if heats else ())
                if aligns:
                    tried.add(attempt)
                    seconds += ALIGNING
                    aligning += ALIGNING
            if m.pictures and place and not n and place.id not in seen:
                seen.add(place.id)
                items.append(dict(item_type='plan', name='camera_snapshot', kwargs=dict(label='snapshot', md=dict(place.md(), sample_name=name))))
            if not n and (m.wait == 'each' or (m.wait == 'start' and not i)):
                wait()
            center = place.at if place else home
            if placed:
                beside_by = tuple(a + b for a, b in zip(m.offset, place.offset if place else (0, 0)))
                center = (center[0] + beside_by[0], center[1] + beside_by[1])
            if m.pattern:
                center = (center[0] + warm * m.creep[0], center[1] + warm * m.creep[1])
            if offsets and place and place.id not in moved:
                moved[place.id], far = untouched([(center[0] + x, center[1] + y) for x, y in offsets], (used or {}).get(place.id), apart, m)
                if far is not None:
                    avoided.append(far)
            if offsets and place:
                center = (center[0] + moved[place.id][0], center[1] + moved[place.id][1])
            axes, now = axes_of(mine, energies[::-1] if back else energies, arc, center if placed else None, shift, exposure)
            if temperature is not None:  # on every scan, so that a changed order of the queue cannot measure at another one
                axes.insert(0, Axis('temperature', dict(values=[temperature], soak=soaks[warm] if leads and not n and not heats and not heated else 0, heater=m.heater)))
            context = dict(piezo_x='piezo.x', **({} if film else {'piezo_y': 'piezo.y'})) if placed else {}
            if m.incidence and m.align and m.align.routine.endswith('hex'):
                context['th_axis'] = 'stage.th'
            title = '_'.join([w for w, on in (('giwaxs', m.incidence), ('rotation', m.rotation), ('map', m.pattern), ('kinetics', m.series)) if on]
                             + ([('energy_scan_back' if again else 'energy_scan')] if energies else [])) or ('waxs_series' if arc else 'exposure')
            item = scan_model.queue_item(
                name=name + ('_bkg' if beside else ''), q='waxs' if shadowed else m.q, geometry='reflection' if m.incidence else 'transmission', exposure=exposure,
                axes=axes, project=place.project if place else '', title=title,
                md=dict(place.md() if place else {}, **({'background': True} if beside else {}), **({'condition': m.condition} if m.condition else {})) or None, context=context or None)
            if m.name_parts is not None:
                item['args'][0]['name_tokens'] = [p.wire() for p in m.name_parts]
            if each_time:
                changing = next(a for a in item['args'][0]['axes'] if (a.get('name') if a['type'] == 'motor' else a['type']) == m.exposures_of)
                changing['exposures'] = [each_time[v] for v in changing['values']]
            if m.align:
                item['args'][0]['if_aligned'] = True  # without a good alignment the angle is unknown, and the worker leaves the sample out
            if offsets:
                part = turn * ways + int(ways > 1 and back != down)
                order = offsets[part * each:(part + 1) * each]
                # A film keeps the height of its alignment, so its spots say nothing about Y.
                item['args'][0]['spots'] = dict(x=[x for x, _ in order], **({} if film else {'y': [y for _, y in order]}), center=[center[0] + shift[0], center[1] + shift[1]])
            for k, axis in enumerate('xy'):  # a move beyond the limits would only fail hours later
                spots = item['args'][0].get('spots')
                reach = [center[k] + shift[k] + v for v in spots.get(axis, [])] if spots else [v for a in axes if a.type == 'spatial' for v in a.params[axis]]
                low, high = (limits or {}).get(f'piezo_{axis}', (-math.inf, math.inf))
                if reach and not (low <= min(reach) and max(reach) <= high):
                    raise ValueError(f'{name} would be measured at {axis.upper()} from {min(reach):g} to {max(reach):g} µm, but the fine stage only reaches from {low:g} to {high:g} µm')
            items.append(item)
            count = math.prod(a.count for a in axes)
            images += count
            mean = sum(each_time.values()) / len(each_time) if each_time else exposure
            seconds += (count * (max(mean, m.series.every) if m.series else mean)
                        + (count // (trial[-1].count if m.series else 1) if energies else 0) * SETTLE)
            last = (energies[0] if back else energies[-1]) if energies else None
            heat = f'Heat to {temperature:g} °C and wait {soaks[warm]:g} s once it is there. ' if temperature is not None and leads and not n and not heated else ''
            where = ('Again, backwards' if again and not beside else f'{shift[0]:+g} µm in X and {shift[1]:+g} µm in Y beside {name}, as background' if beside else ('Align ' if aligns else 'Go to ') + name if place
                     else name + (', around the present position' if placed else ', without moving'))
            if arc and not late and i % 2 and len(arc) > 1:
                now[0] += ' (the other way round)'
            if placed and place and any(beside_by):
                where += f', {beside_by[0]:+g} µm in X and {beside_by[1]:+g} µm in Y beside'
            steps.append(f'{heat}{where}: {", ".join(f"{t:g}" for t in each_time.values()) or f"{exposure:g}"} s on {"WAXS" if shadowed else detectors}' + (f' at {"; ".join(now)}' if now else ''))
        if placed and not place:
            items.append(go_to(home))
            steps.append('Move back to where the stage is now')
    if seen:
        notes.append('Both cameras take a picture of each sample when it is first visited.')
    if avoided:
        notes.append(f'{len(avoided)} of these samples had new spots before, so the spots are moved a little. They are at least {min(avoided):.3g} µm from the earlier ones.')
    if any('the other way round' in s for s in steps):
        notes.append('Every other sample takes the WAXS angles the other way round, which saves a move of the detector. To have one order for all, tick “All samples at one angle”.')
    if len(offsets or ()) > 1:
        notes.append(f'Every image gets its own spot, {apart:.3g} µm from the next. The beam should be smaller than that.')
    scan = next(i['args'][0] for i in items if i['name'] == 'acquire_from_spec')
    notes.append(f'The images are named like {example_name(scan, energy_now)}.')
    if len([w for w in words if w]) > 1:
        notes.append('The changes named first are the slowest: for each of them, all the later ones run through.')
    special = sum(bool(p.exposure or any(p.offset) or (m.pattern and p.pattern) or (m.rotation and p.turn)) for p in m.samples)
    if special:
        notes.append(f'{special} of {len(m.samples)} samples have settings of their own from the list.')
    if any(m.offset):
        notes.append(f'Everything is measured {m.offset[0]:g} µm in X and {m.offset[1]:g} µm in Y beside the saved positions.')
    if m.exposures:
        notes.append('The exposure time is recorded with every image. Compare images of different times per second.')
    if m.wait != 'no':
        notes.append('While it waits, Finch shows a Go button at the top. The scan starts about 2 s after it is pressed.')
    if m.name_parts is not None:
        notes.append('These are file names of your own. Images they would not tell apart are numbered. Staff know the usual names better.')
    if m.incidence and not m.align:
        notes.append('Incidence angles count from the angle saved or aligned with each sample.')
    if m.align:
        unaligned = 'not measured, because its angle is unknown. It is listed under “To look at again”, and the queue goes on' if m.align.go_on else 'where the queue stops'
        notes.append(f'About {ALIGNING} s are counted for each alignment. A sample that cannot be aligned is {unaligned}.')
    if m.q == 'both' and m.arc and min(m.arc) < CLEAR:
        notes.append(f'Below {CLEAR}° the WAXS detector shadows the SAXS detector, so ' + (f'SAXS is taken only from {m.saxs_from:g}° on.' if late else 'use the SAXS images of the larger angles. The others cost no time.'))
    if m.rotation:
        items.append(dict(item_type='plan', name='move_stages', args=[dict(stage_phi=phi_now)]))
        steps.append(f'Rotate back to {phi_now:g}°')
    if active != first:
        warnings.append(f'Afterwards, new data keeps going to {active}, not {first or "the present proposal"}.')
    if m.close_shutter:
        items.append(dict(item_type='plan', name='shclose'))
        steps.append('Close the photon shutter')
    if energies and m.energy_back:
        items.append(dict(item_type='plan', name='mv', args=['energy', energy_now]))
        steps.append(f'Go back to {energy_now:g} eV')
    elif energies:
        warnings.append(f'Afterwards the energy stays at {last:g} eV.')
    if m.close_shutter:
        notes.append('If a scan fails, the queue stops there and the shutter stays open.')
    if not m.open_shutter:
        warnings.append('This does not open the photon shutter.')
    if temps:
        if m.heater_off:
            items.append(dict(item_type='plan', name=f'{m.heater}_off'))
            steps.append('Turn the heater off')
        notes.append(('' if m.heater_off else f'The heater stays at {temps[-1]:g} °C afterwards. ') + 'The time it takes to heat and cool is not counted. The measured temperature is recorded with every image.')
        if max(temps) > HOT:
            warnings.insert(0, f'{max(temps):g} °C is very hot. Check that the heating stage and your samples can take it.')
    seconds += sum(soaks)
    if seconds > LONG:
        warnings.append(f'This takes at least {seconds / 3600:.0f} hours.')
    return dict(items=items, steps=steps, warnings=warnings, notes=notes, runs=scans, images=images, seconds=seconds, align_seconds=aligning, each=each, order=words)


STOP = dict(item_type='instruction', name='queue_stop')
EXCHANGE_SECONDS = 180  # one exchange of the sample exchanger: the old bar back, the new one on the stage


def measure_bars(m: Measurement, reach_um, proposals=None, active=None, *, mounted=None, bars=None, exchange=False, places=None, waits='', waitable=False, **rest):
    """The same for samples on one or more bars, the one on the stage first.

    Between bars the sample exchanger changes them if the worker has a plan for it. Otherwise the photon shutter closes and
    the queue stops, and somebody changes the bar, says so in Finch and presses Start.
    """
    bars = bars or {}
    sequence = night.visits(m.samples, mounted, m.important, m.bars_order)
    fewest = night.exchanges(night.visits(m.samples, mounted), mounted)
    count = night.exchanges(sequence, mounted)
    if len(sequence) < 2 and (not sequence or mounted in (None, sequence[0][0])) and not m.check_first:
        plan = measure(m, reach_um, proposals, active, **rest)
        return dict(plan, night=dict(exchanges=0, fewest=0, exchange_seconds=0, align_seconds=plan['align_seconds'], bars=[bars.get(sequence[0][0], 'the bar') for _ in sequence[:1]], ids=[h for h, _ in sequence[:1]], stops=0, by_itself=0, waits=[]))
    whole = dict(items=[], steps=[], warnings=[], notes=[], runs=0, images=0, seconds=0, align_seconds=0)
    present, going, seen, stops, waiting = mounted, active, set(), 0, []
    for i, (holder, spots) in enumerate(sequence):
        name, final, previous = bars.get(holder, 'the next bar'), i == len(sequence) - 1, present
        if holder != present:
            if exchange and places is not None:  # the exchanger brings a bar from its place, and puts the one on the stage back in its own
                for bar in (holder, present):
                    if bar and not places.get(bar):
                        raise ValueError(f"{bars.get(bar, 'A bar')} {'is in no place of the sample exchanger' if bar == holder else 'is on the stage and has no place to go back to'}. Choose its place on the Sample exchanger page first")
            if exchange:  # the exchange needs the photon shutter closed and the scans after it need it open: the three stay together, whatever is moved
                whole['items'] += [dict(item_type='plan', name='shclose'), dict(item_type='plan', name='exchange_holder', args=[holder]), dict(item_type='plan', name='shopen')]
                whole['steps'] += ['Close the photon shutter', f'The sample exchanger brings {name}', 'Open the photon shutter']
                whole['seconds'] += EXCHANGE_SECONDS
            else:
                whole['items'].append(dict(STOP))
                whole['steps'].append(f'The queue stops. Put {name} on the stage, say so under “On the stage”, and press Start')
            present = holder
        if m.check_first and holder not in seen:  # a bar put in by hand: is it the one that was meant?
            own = (proposals or {}).get(spots[0].id)
            limit = {waits: m.check_timeout} if waitable and waits and m.check_timeout else {}
            hold = dict(item_type='plan', name='wait_for_go', args=[f'Look on the camera: is {spots[0].name} in the beam, and is this {name}? Press Go. If it went in the other way round, say so on Camera or Samples'], **({'kwargs': limit} if limit else {})) if waitable else dict(STOP)
            whole['items'] += [dict(item_type='plan', name='load_sample', args=[holder, spots[0].id, spots[0].updated, reach_um, *([own] if own else [])]), hold]
            whole['steps'].append(f'Go to {spots[0].name}, the first sample of {name}, and wait: look on the camera that it is the right bar, then press ' + (
                f'Go (it goes on by itself after {m.check_timeout // 60:g} min)' if limit else 'Go' if waitable else 'Start'))
            stops += 1
            waiting.append(dict(bar=name, after=whole['seconds'], seconds=m.check_timeout if limit else 0))
        seen.add(holder)
        brought = exchange and holder != previous  # this bar's exchange opened the shutter, and the next one closes it
        part = m.model_copy(update=dict(samples=spots, energy_back=m.energy_back and final, open_shutter=m.open_shutter and not brought,
                                        close_shutter=m.close_shutter if final else m.open_shutter and not exchange))
        plan = measure(part, reach_um, proposals, going, **rest)
        going = next((proposals[p.id] for p in reversed(spots) if (proposals or {}).get(p.id)), going)
        for key in ('items', 'steps'):
            whole[key] += plan[key]
        for key in ('warnings', 'notes'):
            whole[key] += [w for w in plan[key] if w not in whole[key] and (final or not w.startswith('Afterwards')) and not (brought and w.startswith('This does not open'))]
        for key in ('runs', 'images', 'seconds', 'align_seconds'):
            whole[key] += plan[key]
    if not exchange:
        whole['notes'].insert(0, 'Bars are changed by hand here. Afterwards look at the first and the last sample of the new bar on the camera before you press Start: a bar never sits exactly as before.')
    order = list(dict.fromkeys(bars.get(h, 'the next bar') for h, _ in sequence))
    return dict(whole, bars=len(order), each=plan['each'], order=plan['order'],
                night=dict(exchanges=count, fewest=fewest, exchange_seconds=count * EXCHANGE_SECONDS if exchange else 0, align_seconds=whole['align_seconds'], bars=order, ids=list(dict.fromkeys(h for h, _ in sequence)), visits=len(sequence),
                      stops=stops, by_itself=m.check_timeout // 60 if stops and waitable and waits and m.check_timeout else 0, waits=waiting))


class Target(Place):
    at: tuple[float, float]


class Quick(BaseModel):
    """One image, line or grid of piezo positions with the present exposure time."""
    kind: Literal['image', 'line_x', 'line_y', 'grid']
    q: Literal['both', 'saxs', 'waxs'] = 'saxs'
    where: Literal['here', 'spot', 'samples'] = 'here'
    name: str = Field('', max_length=128)
    spot: tuple[float, float] | None = None
    samples: list[Target] = Field([], max_length=200)
    tag: Place | None = None  # the listed sample whose name was given
    width: float = Field(100, gt=0, le=20000, allow_inf_nan=False)
    height: float = Field(100, gt=0, le=20000, allow_inf_nan=False)
    nx: int = Field(5, ge=2, le=1000)
    ny: int = Field(5, ge=2, le=1000)
    exposure: float | None = Field(None, gt=0, le=3600, allow_inf_nan=False)  # detector exposure; None keeps the present one


MAX_QUICK = 1000


def quick(m: Quick, reach_um, proposals=None, home=None, now=False):
    """Queue items for quick scans, after setting the detector exposure if one was typed (an immediate scan has it set before)."""
    items = quick_scans(m, reach_um, proposals, home, now)
    return [dict(item_type='plan', name='det_exposure_time', args=[m.exposure, m.exposure]), *items] if m.exposure and not now else items


def quick_scans(m: Quick, reach_um, proposals, home, now):
    """Around the present position the scans are relative, and so return there by themselves."""
    detectors, half = scan_model.DETECTORS[m.q], (m.width / 2, m.height / 2)
    if m.kind == 'grid' and m.nx * m.ny > MAX_QUICK:
        raise ValueError(f'That is {m.nx * m.ny} points. Use at most {MAX_QUICK}')
    if m.where == 'samples' and not m.samples:
        raise ValueError('Choose at least one sample')
    if m.where != 'samples' and not m.name.strip():
        raise ValueError('Enter a name for this measurement')
    if m.where == 'spot' and (m.spot is None or not all(map(math.isfinite, m.spot))):
        raise ValueError('Click the centre of the scan in the picture first')

    def scan(at, md):
        relative = at is None
        x, y = at or (0, 0)
        if m.kind == 'image':
            return dict(item_type='plan', name='count', args=[detectors], kwargs=dict(num=1, md=md))
        if m.kind == 'grid':
            return dict(item_type='plan', name='rel_grid_scan' if relative else 'grid_scan', args=[
                detectors, Y, y - half[1], y + half[1], m.ny, X, x - half[0], x + half[0], m.nx], kwargs=dict(md=md))
        along, across = (X, Y) if m.kind == 'line_x' else (Y, X)
        a, b = (x, y) if m.kind == 'line_x' else (y, x)
        fixed = [] if relative else [across, b, b]
        return dict(item_type='plan', name='rel_scan' if relative else 'scan',
                    args=[detectors, along, a - half[0], a + half[0], *fixed], kwargs=dict(num=m.nx, md=md))

    def labels(place):
        return dict(sample_name=place.name, **place.md(), **({'project_name': place.project} if place.project else {}))

    named = labels(m.tag) if m.tag else dict(sample_name=m.name.strip())
    if m.where == 'here':
        return [scan(None, named)]
    if m.where == 'spot':
        items = [scan(m.spot, named)]
        if m.kind == 'image':
            items.insert(0, go_to(m.spot))
        return items if now or home is None else [*items, go_to(home)]
    items, proposals = [], proposals or {}
    for place in m.samples:
        own = proposals.get(place.id)
        items.append(dict(item_type='plan', name='load_sample', args=[place.holder_id, place.id, place.updated, reach_um, *([own] if own else [])]))
        items.append(scan(place.at, labels(place)))
    return items
