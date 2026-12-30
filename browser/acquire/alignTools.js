export const UNITS = { um: 'µm', mm: 'mm', deg: '°' };

const AXES = { x: 'X', y: 'Y', z: 'Z', th: 'angle (θ)', theta: 'angle (θ)', chi: 'tilt (χ)', phi: 'rotation (φ)' };
const PLACES = { piezo: 'Fine stage', huber: 'Coarse stage' };
const ROOTS = {
  wbs: 'White beam slits', ssa: 'Secondary source aperture', cslit: 'C slits', eslit: 'E slits', hfmslit: 'Horizontal mirror slits',
  vfmslit: 'Vertical mirror slits', dsa: 'Aperture after the lenses',
};
const SLIT_AXES = { h: 'horizontal position', hg: 'horizontal gap', v: 'vertical position', vg: 'vertical gap', x: 'X', y: 'Y' };
export const GROUPS = [['slit', 'Slits'], ['piezo', 'Fine stage (piezo)'], ['huber', 'Coarse stage (Huber)'], ['mirror', 'Mirrors'], ['other', 'Other']];
export const READINGS = { pin_diode: 'Pin diode', xbpm2: 'Beam monitor 2', xbpm3: 'Beam monitor 3', pil2M: 'SAXS detector', pil900KW: 'WAXS detector' };

export const unitOf = (motor) => UNITS[motor?.units] ?? motor?.units ?? '';

export function motorName(motor) {
  if (!motor) return '';
  const [root, axis] = motor.device.split('.'), last = motor.device.replace(/^(sample_piezo_|stage_)/, '');
  if (PLACES[motor.group]) return `${PLACES[motor.group]} ${AXES[last] || last}`;
  return `${ROOTS[root] || root} ${SLIT_AXES[axis] || axis || ''} (${motor.device})`.replace(/\s+/g, ' ');
}

// Staff see slits first; everybody sees the stages.
export function choices(motors = [], staff) {
  return GROUPS.map(([group, label]) => [label, motors.filter((m) => m.group === group && (m.user || staff))]).filter(([, list]) => list.length);
}

export const startRange = (motor) => ({ um: '200', mm: '1', deg: '0.5' })[motor?.units] || '1';

export const directBeamOn = (info) => info?.direct_beam?.active === true;

export function candidates(shown) {
  const edge = shown.kind === 'edge';
  const only = (text) => (edge ? text : '');
  return [
    { key: 'cen', label: edge ? 'Edge' : 'Centre', of: edge ? 'the edge' : 'the centre', value: shown.cen },
    { key: 'peak', label: 'Peak', of: 'the peak', value: shown.peak, why: only('This scan shows an edge, not a peak') },
    { key: 'com', label: 'Centre of mass', of: 'the centre of mass', value: shown.com, why: only('This scan shows an edge, not a peak') },
    { key: 'left_base', label: 'Left edge', of: 'the left edge', value: shown.left_base, why: only('Use the edge') },
    { key: 'right_base', label: 'Right edge', of: 'the right edge', value: shown.right_base, why: only('Use the edge') },
  ].map((c) => ({ ...c, why: c.value == null ? 'Not found in this scan' : c.why }));
}

export const LINES = {
  cen: ['#b83c2e', ''], peak: ['#1c1c1c', '7 4'], com: ['#318344', '2 3'], left_base: ['#2574b3', '9 3 2 3'], right_base: ['#2574b3', '9 3 2 3'],
  now: ['#7a3fa0', '9 3 2 3'], target: ['#e08a00', ''],
};

export function ticks(low, high, count = 5) {
  const raw = (high - low) / count, size = 10 ** Math.floor(Math.log10(raw)), f = raw / size;
  const step = (f < 1.5 ? 1 : f < 3.5 ? 2 : f < 7.5 ? 5 : 10) * size, out = [];
  for (let v = Math.ceil(low / step - 1e-9) * step; v <= high + step * 1e-9; v += step) out.push(+v.toPrecision(12));
  return [out, step];
}

export const tick = (value, step) => value.toFixed(Math.max(0, Math.min(6, -Math.floor(Math.log10(step) + 1e-9))));
export const compact = (value) => new Intl.NumberFormat('en', { notation: 'compact', maximumSignificantDigits: 3 }).format(value);

// Enough decimals to tell neighbouring points apart.
export function show(value, span, signed = false) {
  if (!Number.isFinite(value)) return '—';
  const decimals = Math.max(0, Math.min(6, 1 - Math.floor(Math.log10(Math.abs(span) / 100 || 1))));
  return (signed && value > 0 ? '+' : '') + value.toFixed(decimals);
}

export function age(updated, now = Date.now()) {
  const seconds = Math.round((now - Date.parse(updated)) / 1000);
  if (!Number.isFinite(seconds)) return '';
  return seconds < 90 ? 'just now' : seconds < 5400 ? `${Math.round(seconds / 60)} min ago` : seconds < 172800 ? `${Math.round(seconds / 3600)} h ago` : `${Math.round(seconds / 86400)} days ago`;
}

export const spanOf = (shown) => {
  const xs = (shown?.x || []).filter((x) => x != null);
  return xs.length > 1 ? Math.max(...xs) - Math.min(...xs) : 0;
};

// The stage is elsewhere than this scan was taken: further from it than the scan was wide.
export function strayed(shown, now) {
  const xs = (shown?.x || []).filter((x) => x != null), span = spanOf(shown);
  return Number.isFinite(now) && xs.length > 1 && (now < Math.min(...xs) - span || now > Math.max(...xs) + span);
}
