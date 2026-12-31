"""Checks a scan drafted on the Experiment page and shows its queue item. No worker connection."""

from dataclasses import asdict
import math
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from . import q_range, scan_model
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
    """The energies themselves, in the order to visit them, each at its own spot around `center` if there are spots."""

    def __init__(self, values, spots=None, center=None):
        super().__init__('energy', dict(settle=SETTLE, values=list(values)))
        self.spots, self.center = spots, center

    @property
    def points(self):
        return self.params['values']

    def wire(self):
        if not self.spots:
            return super().wire()
        x, y = zip(*self.spots)
        return dict(super().wire(), type='energy_path', x=list(x), y=list(y), center=list(self.center))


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


class Place(BaseModel):
    id: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,128}$')
    holder_id: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,128}$')
    updated: float = Field(allow_inf_nan=False)
    name: str = Field(min_length=1, max_length=128)
    project: str = Field('', max_length=2000)
    metadata: Columns = {}
    at: tuple[float, float] | None = None  # saved piezo X and Y

    def md(self):
        return dict(sample_id=self.id, holder_id=self.holder_id, **({'sample_metadata': self.metadata} if self.metadata else {}))


class Grid(BaseModel):
    boundaries: list[float] = Field(min_length=2, max_length=12)
    steps: list[float] = Field(min_length=1, max_length=11)


class Measurement(BaseModel):
    """Single exposures, WAXS arc series or energy scans of listed samples or of the present position."""
    samples: list[Place] = Field(max_length=200)
    here: str = Field('', max_length=128)
    q: Literal['both', 'saxs', 'waxs'] = 'both'
    exposure: float = Field(gt=0, le=3600, allow_inf_nan=False)
    arc: list[float] = Field([], max_length=50)
    energy: Grid | None = None
    energy_back: bool = True
    energy_order: Literal['alternate', 'same'] = 'alternate'
    energy_repeat: bool = False  # each scan again backwards
    spots: tuple[Annotated[float, Field(ge=0, le=5000)], Annotated[float, Field(ge=0, le=5000)]] | None = None  # width and height over which every energy gets its own spot
    temperatures: list[float] = Field([], max_length=50)  # °C; all samples at one before the next
    soak: float = Field(60, ge=0, le=86400, allow_inf_nan=False)  # seconds to wait once the heater has got there
    open_shutter: bool = False
    close_shutter: bool = False


X, Y = 'sample_piezo_x', 'sample_piezo_y'
HOT = 300  # °C, above which the plan asks to check stage and samples
SETTLE = 2.0  # seconds the worker waits after each change of energy


def measure(m: Measurement, reach_um, proposals=None, active=None, energy_now=None, home=None):
    """Queue items for the whole batch, and the same in words. Each sample's data goes to its own proposal."""
    proposals, first = proposals or {}, active
    if bool(m.samples) == bool(m.here.strip()):
        raise ValueError('Choose bookmarked samples, or a name for the present position')
    if m.arc and m.q == 'saxs':
        raise ValueError('Arc angles need the WAXS detector')
    numbers(m.arc)
    if not all(map(waxs_center_allowed, m.arc)):
        raise ValueError('The beamstop cannot protect the detector from 10° through 14°. Choose other arc angles.')
    grid = m.energy and dict(boundaries=m.energy.boundaries, steps=m.energy.steps)
    sweep = parse_axis(dict(type='energy', params=dict(grid=grid, settle=SETTLE))) if grid else None
    energies = sweep.points if sweep else []
    if len(energies) > 500:
        raise ValueError(f'That is {len(energies)} energies for each sample. Use at most 500')
    temps = numbers(m.temperatures)
    if not all(-196 <= t <= 600 for t in temps) or len(set(temps)) != len(temps):
        raise ValueError('Use each temperature once, between -196 and 600 °C')
    path, apart = spread(len(energies), *m.spots) if sweep and m.spots else (None, 0)
    if path and any(at is None for at in ([p.at for p in m.samples] or [home])):
        raise ValueError('The position is not known, so the spots cannot be placed around it')
    items, steps, warnings, notes = [], [], [], []
    if m.open_shutter:
        items.append(dict(item_type='plan', name='shopen'))
        steps.append('Open the photon shutter')
    detectors = dict(both='SAXS and WAXS', saxs='SAXS', waxs='WAXS')[m.q]
    # With temperatures, all samples are measured at one before the heater goes on to the next; every other temperature
    # visits them backwards, which saves moves. The first scan at a temperature sets it and waits.
    visits = [(t, place, j == 0) for k, t in enumerate(temps or [None])
              for j, place in enumerate((m.samples[::-1] if k % 2 else m.samples) or [None])]
    for i, (temperature, place, leads) in enumerate(visits):
        name = place.name if place else m.here.strip()
        # Every other sample runs the series backwards, which saves an arc move between samples.
        arc = m.arc[::-1] if i % 2 else m.arc
        if place:
            own = proposals.get(place.id)
            items.append(dict(item_type='plan', name='load_sample',
                              args=[place.holder_id, place.id, place.updated, reach_um, *([own] if own else [])]))
            if own and own != active:
                steps.append(f'Switch new data to {own}')
                active = own
        # As with the arc, every other energy scan goes back down, and nothing waits for the return.
        down = bool(i % 2) and m.energy_order == 'alternate' and not m.energy_repeat
        for back in ([down, not down] if sweep and m.energy_repeat else [down]):
            axes = [Axis('motor', dict(name='arc', device='waxs.arc', values=arc, speed=scan_model.SLOW))] if arc else []
            if temperature is not None:  # on every scan, so that a changed order of the queue cannot measure at another one
                axes.insert(0, Axis('temperature', dict(values=[temperature], soak=m.soak if leads and not (m.energy_repeat and back) else 0, heater='linkam')))
            context = None
            if sweep:
                order = -1 if back else 1
                axes.append(Energies(energies[::order], path and path[::order], (place.at if place else home) if path else None))
                context = dict(piezo_x='piezo.x', piezo_y='piezo.y') if path else None
            again = m.energy_repeat and back
            items.append(scan_model.queue_item(
                name=name, geometry='transmission', q=m.q, exposure=m.exposure, axes=axes, project=place.project if place else '',
                title='energy_scan_back' if again else 'energy_scan' if sweep else 'waxs_series' if arc else 'exposure',
                md=place.md() if place else None, context=context))
            at = f' at arc {", ".join(f"{a:g}°" for a in arc)}' if arc else ''
            if sweep:
                at += f', at each of {len(energies)} energies from {axes[-1].points[0]:g} to {axes[-1].points[-1]:g} eV'
            where = 'Again, backwards' if again else 'Go to ' + name if place else name + (', around the present position' if path else ', without moving')
            if temperature is not None and leads:
                where = f'Heat to {temperature:g} °C and wait {m.soak:g} s once it is there. ' + where
            steps.append(f'{where}: {m.exposure:g} s on {detectors}{at}')
        if path and not place:
            items.append(go_to(home))
            steps.append('Move back to where the stage is now')
    if path:
        notes.append(f'Every energy gets its own spot, {apart:.3g} µm from the next. The beam should be smaller than that.')
    last = axes[-1].points[-1] if sweep else None
    if active != first:
        warnings.append(f'Afterwards, new data keeps going to {active}, not {first or "the present proposal"}.')
    if m.close_shutter:
        items.append(dict(item_type='plan', name='shclose'))
        steps.append('Close the photon shutter')
    if sweep and m.energy_back:
        items.append(dict(item_type='plan', name='mv', args=['energy', energy_now]))
        steps.append(f'Go back to {energy_now:g} eV')
    elif sweep:
        warnings.append(f'Afterwards the energy stays at {last:g} eV.')
    if m.close_shutter:
        notes.append('If a scan fails, the queue stops there and the shutter stays open.')
    if not m.open_shutter:
        warnings.append('This does not open the photon shutter.')
    if temps:
        notes.append(f'The heater stays at {temps[-1]:g} °C afterwards. The time it takes to heat and cool is not counted.')
        if max(temps) > HOT:
            warnings.insert(0, f'{max(temps):g} °C is very hot. Check that the heating stage and your samples can take it.')
    runs = (len(m.samples) or 1) * len(temps or [None]) * (2 if sweep and m.energy_repeat else 1)
    images = runs * max(1, len(m.arc)) * max(1, len(energies))
    return dict(items=items, steps=steps, warnings=warnings, notes=notes, runs=runs, images=images,
                seconds=images * (m.exposure + (SETTLE if sweep else 0)) + m.soak * len(temps))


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
