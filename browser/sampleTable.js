import { kindOf } from './scanKinds';

// One name for the scans of a sample: what the file name adds (energy, angle, distance) is taken off.
export function sampleOf(name) {
  const plain = String(name ?? '').replace(/_?\{[^}]*\}/g, '')
    .replace(/_*\d+(?:\.\d+)?k?eV/gi, '').replace(/_*wa-?\d+(?:\.\d+)?/gi, '').replace(/_*sdd[\d.]+m?/gi, '').replace(/(?:eV)?(?:_wa)?(?:_?sdd)?(?:mm)?$/, '')
    .replace(/_{2,}/g, '_').replace(/^_+|_+$/g, '');
  return plain || 'no name';
}

const DETECTORS = { pil2M: 'saxs', pil900KW: 'waxs' };

// Rows of the catalog, newest first, into one row for each sample. `only` leaves out what is not a measurement.
export function summarize(rows, only = false) {
  const samples = new Map();
  for (const row of rows) {
    if (only && kindOf(row) !== 'measurement') continue;
    const name = sampleOf(row.sample_name), s = samples.get(name) || { name, scans: 0, measurements: 0, saxs: 0, waxs: 0, ok: 0, stopped: 0, failed: 0, unfinished: 0, energies: new Set(), energyScans: 0, last: '', uids: [] };
    samples.set(name, s);
    s.scans++;
    if (kindOf(row) === 'measurement') s.measurements++;
    for (const d of String(row.detectors || '').split(', ')) if (DETECTORS[d]) s[DETECTORS[d]]++;
    if (row.exit_status === 'success') s.ok++;
    else if (row.exit_status === 'abort') s.stopped++;
    else if (row.exit_status === 'fail') s.failed++;
    else s.unfinished++;
    if ((row.motors || []).includes('energy')) s.energyScans++;
    else if (Number.isFinite(row.energy_ev)) s.energies.add(Math.round(row.energy_ev));
    if (row.time > s.last) s.last = row.time;
    s.uids.push(row.uid);
  }
  return [...samples.values()].map((s) => ({ ...s, energy: energyText([...s.energies].sort((a, b) => a - b), s.energyScans) }));
}

export function energyText(values, scans) {
  const kev = (v) => (v / 1000).toFixed(2).replace(/0$/, '');
  const fixed = !values.length ? '' : values.length === 1 ? `${kev(values[0])} keV` : `${values.length} energies, ${kev(values[0])} to ${kev(values.at(-1))} keV`;
  return [fixed, scans ? `${scans} energy scan${scans > 1 ? 's' : ''}` : ''].filter(Boolean).join(' · ');
}

const KEYS = { name: 'name', scans: 'scans', measurements: 'measurements', saxs: 'saxs', waxs: 'waxs', last: 'last', failed: 'failed', stopped: 'stopped', unfinished: 'unfinished', ok: 'ok' };
export function sortRows(rows, key, descending) {
  const field = KEYS[key] || 'last', sign = descending ? -1 : 1;
  return [...rows].sort((a, b) => sign * (typeof a[field] === 'string' ? a[field].localeCompare(b[field], undefined, { numeric: true }) : a[field] - b[field]) || a.name.localeCompare(b.name));
}
