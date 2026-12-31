import { EDGES, energyCount, regionsAt } from './edges';

// What people type: "0, 20", "30 to 200 by 5, 195 to 30 by 5", or both mixed. NaN where it cannot be read.
export function numbers(text) {
  return String(text).trim().split(/[,;]+/).flatMap((part) => {
    const range = part.trim().match(/^(-?[\d.]+)\s*(?:to|\.\.|–)\s*(-?[\d.]+)\s*(?:by|every|step|in steps of)\s*([\d.]+)$/i);
    if (!range) return part.trim().split(/\s+/).filter(Boolean).map(Number);
    const [from, to, step] = range.slice(1).map(Number);
    if (!(step > 0) || ![from, to].every(Number.isFinite) || Math.abs(to - from) / step > 5000) return [NaN];
    return Array.from({ length: Math.floor(Math.abs(to - from) / step + 1e-6) + 1 }, (_, i) => +(from + i * step * Math.sign(to - from)).toFixed(6));
  });
}

// Temperatures may each have their own wait in brackets: "25, 50 (1800), 38 to 48 by 0.2".
export function temperatures(text, soak) {
  const values = [], waits = [];
  for (const part of String(text).split(/[,;]+/).filter((p) => p.trim())) {
    const [, body, own] = part.match(/^([^(]*)(?:\(\s*([\d.]+)\s*s?\s*\))?\s*$/) || [null, 'x'];
    const found = numbers(body);
    values.push(...(found.length ? found : [NaN]));
    waits.push(...found.map(() => (own === undefined ? Number(soak) : Number(own))));
  }
  return { values, waits };
}

// How far apart the spots are, worked out as the server does: columns and rows as even as they can be.
export function apart(count, width, height) {
  if (!(count > 1)) return 0;
  let best = 0;
  for (let nx = 1; nx <= count; nx += 1) {
    const ny = Math.ceil(count / nx), gap = Math.min(nx > 1 ? width / (nx - 1) : Infinity, ny > 1 ? height / (ny - 1) : Infinity);
    best = Math.max(best, gap);
  }
  return best;
}

// Everything that can change during a measurement, slowest first: the order in which the scan nests them.
export const CHANGES = {
  temperature: 'Temperature', arc: 'WAXS angle', phi: 'Rotation of the sample', energy: 'X-ray energy', incidence: 'Incidence angle (films, grazing)',
  positions: 'Position on the sample (line or map)', time: 'Time (the same image again and again)' };

// Where to start for the usual experiments. Anything can be added to them.
export const STARTS = {
  image: ['One image', []], arc: ['Images at several WAXS angles', ['arc']], incidence: ['Thin films at grazing incidence', ['arc', 'incidence']],
  positions: ['Several positions, a line or a map', ['positions']], energy: ['Energy scan across an absorption edge', ['energy']],
  temperature: ['Images at several temperatures', ['temperature']], phi: ['Rotation series (gratings, CD-SAXS, tomography)', ['phi']],
  time: ['Images again and again over time', ['time']] };

export const FIRST = { on: [], q: 'both', exposure: '1', arc: '0, 20', arcLast: false, saxsFrom: '15', pictures: false, temps: '30, 60, 90', soak: '120', heaterOff: true, creepX: '0', creepY: '0', edge: 'Fe K', regions: regionsAt(EDGES['Fe K']), shift: '0', count: 80,
  back: true, order: 'alternate', repeat: false, incidence: '0.1, 0.2', align: 'once', routine: 'alignment_gisaxs', alignAngle: '0.15', goOn: true, phiFrom: '-60', phiTo: '60', phiStep: '1',
  phiRef: true, phiZero: '0', mapX: '200', mapNx: '3', mapY: '0', mapNy: '1', mapStart: 'middle', times: '20', every: '10', spots: false, spotImages: '1', spotsX: '200', spotsY: '200',
  moveX: '0', moveY: '0', beside: false, besideX: '0', besideY: '1000', suffix: '', condition: '', open: true, close: true,
  heater: 'linkam', together: true, wait: 'no', waitFor: '', eachOf: 'no', eachTimes: '0.5, 5', ownName: false, nameParts: [] };

// What a file name can show: what it is called, letters in front, digits, unit. As smi-plans writes them.
export const NAME_PARTS = {
  energy: ['energy', '', 2, 'eV'], arc: ['WAXS angle', 'wa', 1, ''], distance: ['detector distance', 'sdd', 1, 'mm'], temperature: ['temperature', '', 1, 'C'], phi: ['rotation', 'phi', 2, ''],
  incidence: ['incidence angle', 'ai', 3, ''], x: ['place in X', 'x', 0, ''], y: ['place in Y', 'y', 0, ''], number: ['image number', 'n', null, ''], time: ['elapsed time', 't', 1, 's'],
  exposure: ['exposure time', '', null, 's'], text: ['text', 'text', null, ''] };

// The parts that this measurement records.
export function partsFor(s) {
  const has = (k) => s.on.includes(k);
  return ['energy', 'arc', 'distance', ...['temperature', 'phi', 'incidence'].filter(has), ...(has('positions') ? [...(+s.mapX > 0 && +s.mapNx > 1 ? ['x'] : []), ...(+s.mapY > 0 && +s.mapNy > 1 && !has('incidence') ? ['y'] : [])] : []),
    ...(has('time') || (s.spots && !has('positions') && +s.spotImages > 1) ? ['number', 'time'] : []), 'exposure', 'text'];
}

export const USUAL_NAME = (s) => partsFor(s).filter((k) => k !== 'text' && (k !== 'exposure' || s.eachOf !== 'no')).map((part) => ({ part }));

export function exampleName(s, sample = 'sample') {
  const first = { energy: s.on.includes('energy') ? +s.regions.from : 16100, arc: s.on.includes('arc') ? numbers(s.arc)[0] : 20, distance: 5000, temperature: temperatures(s.temps, 0).values[0], phi: +s.phiFrom,
    incidence: numbers(s.incidence)[0], x: 0, y: 0, number: 0, time: 0, exposure: s.eachOf !== 'no' && s.on.includes(s.eachOf) ? numbers(s.eachTimes)[0] : +s.exposure };
  return [sample + s.suffix.trim(), ...s.nameParts.map((p) => { const [, label, digits, unit] = NAME_PARTS[p.part], v = first[p.part];
    if (p.part === 'text') return p.label ?? label;
    const shown = p.part === 'number' ? '00000' : p.part === 'exposure' ? String(v) : Number(v).toFixed(p.digits ?? digits);
    return (p.label ?? label) + (p.part === 'arc' && p.digits === undefined ? shown.padStart(4, '0') : shown) + unit; })].filter(Boolean).join('_');
}

const OLD = { arc: ['arc'], energy: ['energy'], temperature: ['temperature'] };
// Settings kept by an earlier version had one kind instead of a list of changes.
export const upgraded = ({ kind, ...settings }) => ({ ...FIRST, ...(kind ? { on: OLD[kind] || [] } : {}), ...settings });

export const startOf = (on) => Object.keys(STARTS).find((k) => [...STARTS[k][1]].sort().join() === [...on].sort().join()) || '';

export const boundaries = ({ regions, shift }) => [regions.from, ...regions.rows.map((r) => r.to)].map((v) => Number(v) + (Number(shift) || 0));

// The part of the request that says what changes. The server builds the scan from it.
export function wire(s) {
  const has = (k) => s.on.includes(k), spread = s.spots && !has('positions');
  return {
    arc: has('arc') && s.q !== 'saxs' ? numbers(s.arc) : [], arc_last: s.arcLast, saxs_from: s.saxsFrom === '' ? 15 : +s.saxsFrom, pictures: s.pictures, suffix: s.suffix.trim(), condition: s.condition.trim(),
    ...(has('temperature') ? { temperatures: temperatures(s.temps, s.soak).values, soak: Number(s.soak), soaks: temperatures(s.temps, s.soak).waits, heater: s.heater, heater_off: s.heaterOff, creep: has('positions') ? [+s.creepX || 0, has('incidence') ? 0 : +s.creepY || 0] : [0, 0] } : {}),
    ...(s.wait !== 'no' ? { wait: s.wait, wait_for: s.waitFor.trim() } : {}),
    ...(s.eachOf !== 'no' && has(s.eachOf) ? { exposures: numbers(s.eachTimes), exposures_of: s.eachOf } : {}),
    ...(s.ownName ? { name_parts: s.nameParts.map((p) => (p.part === 'text' ? { ...p, label: p.label ?? 'text' } : p)) } : {}),
    ...(has('phi') ? { rotation: { start: +s.phiFrom, stop: +s.phiTo, step: +s.phiStep, reference: s.phiRef ? +s.phiZero : null } } : {}),
    ...(has('energy') ? { energy: { boundaries: boundaries(s), steps: s.regions.rows.map((r) => +r.step) }, energy_back: s.back, energy_order: s.order, energy_repeat: s.repeat } : {}),
    ...(has('incidence') ? { incidence: numbers(s.incidence), align: s.align === 'no' ? null : { routine: s.routine, angle: +s.alignAngle, when: s.align, go_on: s.goOn, together: s.together } } : {}),
    ...(has('positions') ? { pattern: { width: +s.mapX, height: has('incidence') ? 0 : +s.mapY, nx: +s.mapNx, ny: has('incidence') ? 1 : +s.mapNy, start: s.mapStart } } : {}),
    ...(has('time') ? { series: { count: +s.times, every: +s.every } } : spread && +s.spotImages > 1 ? { series: { count: Math.round(+s.spotImages), every: 0 } } : {}),
    spots: spread ? [+s.spotsX, has('incidence') ? 0 : +s.spotsY] : null, offset: [+s.moveX || 0, has('incidence') ? 0 : +s.moveY || 0],
    background: s.beside ? [+s.besideX, has('incidence') ? 0 : +s.besideY] : null };
}

const all = (text, test = () => true) => { const v = numbers(text); return v.length > 0 && v.every((n) => Number.isFinite(n) && test(n)); };

// The first thing that is missing or cannot be right, in the user's words.
export function problemOf(s) {
  const has = (k) => s.on.includes(k), bounds = boundaries(s);
  if (!(+s.exposure > 0)) return 'Enter an exposure time above 0 s.';
  if (has('temperature') && !(temperatures(s.temps, s.soak).values.length && temperatures(s.temps, s.soak).values.every(Number.isFinite))) return 'Enter the temperatures in °C, such as 30, 60, 90 or 30 to 90 by 10.';
  if (has('temperature') && !(+s.soak >= 0)) return 'Enter the waiting time in seconds, or 0.';
  if (has('arc') && s.q === 'saxs') return 'WAXS angles need the WAXS detector. Choose SAXS and WAXS, or untick WAXS angle.';
  if (has('arc') && !all(s.arc)) return 'Enter the WAXS angles in degrees, such as 0, 20.';
  if (has('phi') && ![s.phiFrom, s.phiTo, ...(s.phiRef ? [s.phiZero] : [])].every((v) => String(v).trim() && Number.isFinite(+v))) return 'Enter the rotation angles in degrees.';
  if (has('phi') && !(+s.phiStep > 0)) return 'Enter a rotation step above 0°.';
  if (has('energy') && bounds.some((b, i) => i && !(b > bounds[i - 1]))) return 'Each energy region must end above the one before.';
  if (has('energy') && s.regions.rows.some((r) => !(+r.step > 0))) return 'Enter an energy step above 0 eV.';
  if (has('incidence') && !all(s.incidence)) return 'Enter the incidence angles in degrees, such as 0.1, 0.2.';
  if (has('incidence') && s.align !== 'no' && !(+s.alignAngle >= 0.02 && +s.alignAngle <= 2)) return 'Enter an angle between 0.02° and 2° for the alignment.';
  if (has('positions') && !((+s.mapNx > 1 && +s.mapX > 0) || (!has('incidence') && +s.mapNy > 1 && +s.mapY > 0))) return 'Enter at least 2 positions and a size above 0 µm.';
  if (s.eachOf !== 'no' && has(s.eachOf) && !(all(s.eachTimes, (t) => t > 0) && numbers(s.eachTimes).length === numbers(s[s.eachOf]).length)) return `Enter one exposure time for each ${s.eachOf === 'arc' ? 'WAXS' : 'incidence'} angle, under Advanced.`;
  const lost = s.ownName && s.nameParts.find((p) => !partsFor(s).includes(p.part));
  if (lost) return `Your file name has the ${NAME_PARTS[lost.part][0]}, which this measurement does not have. Remove it under Advanced.`;
  if (s.ownName && s.nameParts.some((p) => !/^[A-Za-z0-9_.+-]*$/.test(p.label ?? ''))) return 'Use letters, digits, - _ + and . in your file name.';
  if (has('time') && !(+s.times >= 2 && Number.isInteger(+s.times))) return 'Enter how many images to take over time, at least 2.';
  if (s.spots && !has('positions') && !(+s.spotsX >= 0 && +s.spotsY >= 0 && Math.max(+s.spotsX, has('incidence') ? 0 : +s.spotsY) > 0)) return 'Enter the area for the new spots.';
  if (s.beside && has('incidence') && !+s.besideX) return 'For films the background can only be beside the sample in X, because Y is the height.';
  if (s.beside && !(+s.besideX || +s.besideY)) return 'Enter how far beside the sample the background is.';
  if (!/^[A-Za-z0-9_.+-]*$/.test(s.suffix.trim())) return 'Use letters, digits, - _ + and . in the text added to the names.';
  return '';
}

// How many images one sample gets, or null while something is not filled in.
export function imagesOf(s) {
  if (problemOf(s)) return null;
  const has = (k) => s.on.includes(k), n = [];
  if (has('temperature')) n.push(temperatures(s.temps, s.soak).values.length);
  if (has('arc')) n.push(numbers(s.arc).length);
  if (has('phi')) n.push(Math.floor(Math.abs(s.phiTo - s.phiFrom) / s.phiStep + 1e-6) + 1 + (s.phiRef ? 2 : 0));
  if (has('energy')) n.push(energyCount(s.regions) * (s.repeat ? 2 : 1));
  if (has('incidence')) n.push(numbers(s.incidence).length);
  if (has('positions')) n.push((+s.mapX > 0 ? +s.mapNx : 1) * (+s.mapY > 0 && !has('incidence') ? +s.mapNy : 1));
  if (has('time')) n.push(+s.times);
  else if (s.spots && !has('positions') && +s.spotImages > 1) n.push(Math.round(+s.spotImages));
  return n;
}
