import { useEffect, useRef } from 'react';

// What detector images and reduced maps share, and what the Phoebus screens do too: drag or scroll
// zooms, a double click shows everything, Shift + click puts a cursor with lineouts, Ctrl + drag
// takes a line profile. A range is [start, end] and may run backwards.
const STEP = 1.25,
  BAND = 0.22;
export const HINT = 'Drag or scroll: zoom · Double click: whole · Shift + click: cursor · Ctrl + drag: line profile';
export const MASKED = '#8c8c8c';

const span = ([a, b]) => b - a;

// Zoom about a point, never past the whole image nor closer than a few pixels.
export function zoomAt(view, full, point, factor, least = 1 / 500) {
  const next = {};
  for (const axis of ['x', 'y']) {
    const all = span(full[axis]), size = span(view[axis]);
    const share = Math.max(least, Math.min(1, Math.abs((size * factor) / all)));
    const part = (point[axis] - view[axis][0]) / size;
    const start = (point[axis] - full[axis][0]) / all - part * share;
    const inside = Math.max(0, Math.min(1 - share, start));
    next[axis] = [full[axis][0] + inside * all, full[axis][0] + (inside + share) * all];
  }
  return isWhole(next, full) ? null : next;
}

export function isWhole(view, full) {
  return ['x', 'y'].every((axis) => Math.abs(span(view[axis]) / span(full[axis])) > 0.999);
}

// A dragged box, cut at the edges and turned the way the axes run.
export function boxView(a, b, full) {
  const next = {};
  for (const axis of ['x', 'y']) {
    const [start, end] = full[axis], forward = end > start;
    const cut = (v) => (forward ? Math.max(start, Math.min(end, v)) : Math.max(end, Math.min(start, v)));
    const ends = [cut(a[axis]), cut(b[axis])].sort((p, q) => (forward ? p - q : q - p));
    if (ends[0] === ends[1]) return null;
    next[axis] = ends;
  }
  return next;
}

// React's own wheel listener cannot stop the page from scrolling.
export function useWheelZoom(locate, view, full, navigate) {
  const node = useRef(null), now = useRef({});
  now.current = { locate, view, full, navigate };
  useEffect(() => {
    const element = node.current;
    if (!element) return;
    const wheel = (e) => {
      const { locate: find, view: seen, full: all, navigate: go } = now.current;
      const point = go && all && find(e, element), turn = e.deltaY || e.deltaX;
      if (!point?.inside || !turn) return;
      e.preventDefault();
      e.stopPropagation();
      go(zoomAt(seen || all, all, point, turn < 0 ? 1 / STEP : STEP));
    };
    element.addEventListener('wheel', wheel, { passive: false, capture: true });
    return () => element.removeEventListener('wheel', wheel, { capture: true });
  }, []);
  return node;
}

// Where a log scale starts: one count, unless the values are small fractions.
export const logFloor = (top) => (top >= 10 ? 1 : top / 1e4);

// Heatmap values: nothing is drawn (so the grey background shows) for missing, negative and masked
// pixels. 0 is a measurement and gets the lowest color, as does everything below the low limit.
export function colorValues(z, log, low, valid, signed = false) {
  return z.map((row, j) => row.map((v, i) => {
    if (v == null || (v < 0 && (log || !signed)) || (valid && !valid[j]?.[i])) return null;
    return log ? Math.log10(Math.max(v, low)) : v;
  }));
}

function lineout(points, values, log) {
  const top = Math.max(0, ...values.filter(Number.isFinite));
  const low = log ? logFloor(top || 1) : Math.min(0, ...values.filter(Number.isFinite));
  const at = log ? (v) => Math.log10(Math.max(v, low) / low) / Math.log10(top / low) : (v) => (v - low) / (top - low);
  return { top, parts: points.map((p, i) => [p, values[i] == null || !(top > low) ? null : Math.max(0, Math.min(1, at(values[i])))]) };
}

// q (1/nm) of a pixel of the SAXS picture, from what the calculation used. Picture rows count up from the bottom, its row 0 being the last row of the detector.
export function qAt(saxs, pixelMm, rows, col, row) {
  if (!saxs) return null;
  const r = Math.hypot(col - saxs.col, rows - 1 - row - saxs.row) * pixelMm;
  return (4 * Math.PI * Math.sin(Math.atan(r / saxs.sdd_mm) / 2)) / (saxs.wavelength_angstrom / 10);
}

const short = (v) => (v == null ? 'masked' : Number.isInteger(v) ? v : Number(v.toPrecision(4)));

// The cursor with the row and column through it, drawn in bands along the bottom and the left.
export function cursorOverlay(cross, view, log, names = ['x', 'y'], more = '') {
  if (!cross) return { traces: [], shapes: [], annotations: [] };
  const [a, b] = view.x, [c, d] = view.y, [x, y] = cross.at;
  const row = lineout(cross.x, cross.row, log), column = lineout(cross.y, cross.column, log);
  const trace = { type: 'scatter', mode: 'lines', line: { color: '#ffe14d', width: 1.3 }, hoverinfo: 'skip', showlegend: false };
  // Filled traces, because a shape would lie either under the image or over the lineouts
  const band = (x0, x1, y0, y1) => ({ type: 'scatter', mode: 'lines', fill: 'toself', fillcolor: 'rgba(0,0,0,.55)', line: { width: 0 },
    hoverinfo: 'skip', showlegend: false, x: [x0, x1, x1, x0, x0], y: [y0, y0, y1, y1, y0] });
  const line = { type: 'line', layer: 'above', line: { color: '#ff4fd8', width: 1 } };
  const note = { xref: 'x domain', yref: 'y domain', showarrow: false, font: { color: 'white', size: 13 }, bgcolor: 'rgba(0,0,0,.6)' };
  return {
    traces: [
      band(a, b, c, c + (d - c) * BAND),
      band(a, a + (b - a) * BAND, c + (d - c) * BAND, d),
      { ...trace, x: row.parts.map(([p]) => p), y: row.parts.map(([, v]) => (v == null ? null : c + v * (d - c) * BAND * 0.9)) },
      { ...trace, x: column.parts.map(([, v]) => (v == null ? null : a + v * (b - a) * BAND * 0.9)), y: column.parts.map(([p]) => p) },
    ],
    shapes: [
      { ...line, x0: x, x1: x, y0: c, y1: d },
      { ...line, x0: a, x1: b, y0: y, y1: y },
    ],
    annotations: [{ ...note, x: 1, y: 1, xanchor: 'right', yanchor: 'top',
      text: `Cursor ${names[0]} ${short(cross.label?.[0] ?? x)}  ${names[1]} ${short(cross.label?.[1] ?? y)}  value ${short(cross.value)}${more}` }],
  };
}
