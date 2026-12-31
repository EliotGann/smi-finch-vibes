// What the Beam setup page works out from readings: no requests, no drawing.

export const LADDER = [1e6, 1e5, 1e4, 1e3, 100, 10, 1];
export const WARN = 1e5, DANGER = 1e6; // counts per pixel and second: a clear warning, and red
export const MORE_BEAM = 2; // times the reading of beam monitor 3 at the last picture: more than that, and the worker no longer trusts the last picture
export const SHOT_LIMIT = 2e5; // above this predicted peak the worker refuses a shot
export const SATURATED = 2 ** 20 - 1; // the counter of one pixel
export const PIXEL_MM = 0.172;
// Whether the shadow of the beamstop moves to higher columns when its X grows. Check it at the beamline: it decides which way the buttons and clicks move it.
export const SHADOW_SIGN = 1;

export function factorName(f) {
  if (f == null) return 'unknown';
  if (f < 1.2) return 'none';
  const power = Math.log10(f);
  return f >= 1000 ? (Math.abs(power - Math.round(power)) < 0.05 ? `1e${Math.round(power)}` : f.toExponential(1).replace('e+', 'e')) : String(Number(f.toPrecision(3)));
}
export const same = (a, b) => a != null && Math.abs(Math.log(a / b)) < Math.log(1.25);
// The next lower factor of the usual ones, or null at none.
export const stepLess = (att) => (att == null ? null : LADDER.find((f) => f < att / 1.25) ?? null);

export function rate(v) {
  if (v == null || !Number.isFinite(v)) return '—';
  if (v >= 1e4 || (v > 0 && v < 0.1)) return v.toExponential(1).replace('e+', 'e');
  return String(Number(v.toPrecision(3)));
}
export const level = (v) => (v >= DANGER ? 'danger' : v >= WARN ? 'warn' : '');

// A shot of one detector at about this energy tells what the next attenuation would give.
// A record without the key counts as taken without beam.
export const isDark = (last) => !last || last.dark !== false;

export function predict(last, status, bs, next) {
  if (!last || isDark(last) || last.direct || !last.attenuation || !(last.peak_rate >= 0) || !(next > 0) || status?.attenuation == null) return null;
  const near = (a, b, limit) => a == null || b == null || Math.abs(a - b) <= limit; // the worker's own idea of the same geometry
  if (last.flux != null && status.xbpm3 != null && Math.abs(status.xbpm3) > MORE_BEAM * last.flux) return null;
  if (!near(last.energy, status.energy, 100) || !near(last.arc, status.waxs_arc, 0.5) || !near(last.stop_x, bs?.x, 0.5)) return null;
  return last.peak_rate * last.attenuation / next;
}

// Where the last direct beam shot found the beam, if it did.
// The worker names the beamstop that is in ("rod"), or says "rod_removed", "displaced" or "none". Up to 2 mm beside the
// saved place it still takes pictures, for centring the beamstop; it checks that itself.
export function beamstopNow(published) {
  if (!published || published.error) return null;
  const { kind, state, x, saved_x: saved } = published, off = Math.abs(x - saved);
  const now = state === 'rod' || state === 'pin' || (state === 'displaced' && off <= 2) ? 'in' : /_removed$/.test(state) ? 'out'
    : state === 'displaced' ? (off > 2 ? 'not at its saved place' : 'not in') : 'not in';
  return { ...published, kind: kind && kind !== 'none' ? kind : 'beamstop', state: now };
}

export const measuredCentre = (last) => (last?.direct && !isDark(last) ? last.centroid || (last.analysis?.centre_x != null ? [last.analysis.centre_x, last.analysis.centre_y] : null) : null);

export function when(at, now = Date.now()) {
  const t = typeof at === 'number' ? at * 1000 : Date.parse(at);
  if (!Number.isFinite(t)) return '';
  const minutes = Math.round((now - t) / 60000), clock = new Date(t).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  return minutes < 1 ? `${clock}, just now` : minutes < 60 ? `${clock}, ${minutes} min ago` : clock;
}

export const mm = (v, digits = 3) => (Number.isFinite(v) ? `${v.toFixed(digits)} mm` : '—');
// Two finite numbers, or null. An older worker publishes the stored lists as text, "[741.2, 1102.5]".
export function pair(value) {
  let p = value;
  if (typeof p === 'string') try { p = JSON.parse(p); } catch { return null; }
  return Array.isArray(p) && p.length === 2 && p.every(Number.isFinite) ? p : null;
}

// What the worker published, with every place in the pictures checked once, here.
export function readSetup(published) {
  if (!published) return published;
  const each = (group, change) => Object.fromEntries(Object.entries(group || {}).filter(([, v]) => v).map(([det, v]) => [det, change(v)]));
  return { ...published, beamstop: beamstopNow(published.beamstop), centre: each(published.centre, pair),
    md: each(published.md, (md) => ({ ...md, beam_centre: pair(md.beam_centre) })),
    last: each(published.last, (last) => ({ ...last, peak: pair(last.peak), centroid: pair(last.centroid) })) };
}

// The last save cannot be taken back when an older worker recorded the values before it as text.
export const undoWhy = (setup) => (typeof [...(setup?.saved || [])].reverse().find((r) => !r.undone)?.old_md === 'string'
  ? 'The last save cannot be undone: the values before it were recorded as text. Save the direct beam again instead.' : '');

export const pixels = (p) => (p ? `(${p.map((v) => Number(v.toFixed(1))).join(', ')})` : '—');

// The change of beamstop X that moves its shadow right by this many pixels, or one step to the left (-1) or right (1) in mm.
export const shadowStep = (direction, step) => SHADOW_SIGN * direction * step;
export const shadowToMm = (pixelsRight) => SHADOW_SIGN * pixelsRight * PIXEL_MM;

// Where the shadow of the beamstop is, from its position and the saved direct beam. Null when something is not known.
export function shadowColumn(setup) {
  const bs = setup?.beamstop, beam = setup?.centre?.saxs;
  if (!bs || !beam || !Number.isFinite(bs.x) || !Number.isFinite(bs.saved_x)) return null;
  return beam[0] + SHADOW_SIGN * (bs.x - bs.saved_x) / PIXEL_MM;
}

// The text for the Olog entry: the results as they stand, in plain words.
export function ologText({ status, setup, places, snapshot, now = new Date() }) {
  const lines = [`Beam setup, ${now.toLocaleString()}`];
  const att = status?.attenuation;
  lines.push(`Energy ${status?.energy == null ? 'unknown' : `${status.energy.toFixed(0)} eV`}, ring ${status?.ring_current == null ? 'unknown' : `${status.ring_current.toFixed(0)} mA`}, `
    + `XBPM2 ${rate(status?.xbpm2)}, XBPM3 ${rate(status?.xbpm3)}, feedback ${feedbackWords(status?.feedback)}.`);
  const bs = setup?.beamstop;
  if (bs) lines.push(`SAXS beamstop (${bs.kind}): ${bs.state}, X ${mm(bs.x)}, saved ${mm(bs.saved_x)}.`);
  for (const det of ['saxs', 'waxs']) {
    const last = setup?.last?.[det], centre = setup?.centre?.[det];
    if (last) lines.push(`${det.toUpperCase()} ${last.direct ? 'direct beam shot' : 'shot'}${last.label ? ` "${last.label}"` : ''}, scan ${last.scan_id ?? '?'}: ${last.exposure} s, attenuation ${factorName(last.attenuation)}, `
      + `peak ${rate(last.peak_rate)} counts/pixel/s at ${pixels(last.peak)}${measuredCentre(last) ? `, centre ${pixels(measuredCentre(last))}` : ''}, ${when(last.at)}.`);
    if (centre) lines.push(`${det.toUpperCase()} direct beam saved at ${pixels(centre)}.`);
  }
  const w = setup?.waxs_beamstop;
  if (w) lines.push(`WAXS beamstop at arc ${w.arc}°: X ${mm(w.x)}, formula ${mm(w.expected_x)}.`);
  for (const r of setup?.saved || []) if (!r.undone) lines.push(`Saved ${r.what || r.kind}: ${Object.entries(r).filter(([k]) => !['what', 'kind', 'at', 'by', 'who', 'undone'].includes(k)).map(([k, v]) => `${k} ${JSON.stringify(v)}`).join(', ')} (${when(r.at)}).`);
  if (places?.length) lines.push(`Places: ${places.map((p) => p.name).join(', ')}.`);
  if (snapshot) lines.push(`Beam position snapshot: ${snapshot}.`);
  return lines.join('\n');
}

export function feedbackWords(f) {
  if (!f || (f.pitch == null && f.roll == null)) return 'unknown';
  if (f.pitch && f.roll) return 'on';
  if (!f.pitch && !f.roll) return 'off';
  return `pitch ${f.pitch ? 'on' : 'off'}, roll ${f.roll ? 'on' : 'off'}`;
}
