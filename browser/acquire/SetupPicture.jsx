import React, { useEffect, useMemo, useState } from 'react';
import { Plot } from '../ui';
import { openRun } from '../windows';
import { GestureCanvas } from '../ImageMeasurements';
import { Contrast, palettes } from '../contrast';
import { colorValues, logFloor, MASKED } from '../imageView';
import { SATURATED, factorName, isDark, measuredCentre, pixels, rate, shadowColumn, when } from './setupLogic';

const MARKS = { saved: '#ff4fd8', measured: '#ffb000', beamstop: '#00c8ff', proposal: '#7CFC00' };
const line = (color, dash, vertical, at) => ({ type: 'line', layer: 'above', line: { color, width: 1.2, dash }, ...(vertical
  ? { xref: 'x', yref: 'paper', x0: at, x1: at, y0: 0, y1: 1 } : { xref: 'paper', yref: 'y', x0: 0, x1: 1, y0: at, y1: at }) });

// The last SAXS or WAXS picture of the setup, in the colours of the Analysis pages: log scale by default, grey only where a pixel is masked or negative.
// A click only proposes; nothing here moves anything.
export function DetectorPicture({ det, setup, request, look, proposal, onPick }) {
  const last = setup?.last?.[det], uid = last?.uid, saved = setup?.centre?.[det];
  const [view, setView] = useState({}), [data, setData] = useState(null), [problem, setProblem] = useState(''), [cursor, setCursor] = useState(null);
  const area = view.x && view.y ? JSON.stringify([Math.floor(Math.min(...view.x)), Math.ceil(Math.max(...view.x)), Math.floor(Math.min(...view.y)), Math.ceil(Math.max(...view.y))]) : '';
  useEffect(() => {
    if (!uid) return undefined;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      const [x0, x1, y0, y1] = area ? JSON.parse(area) : [];
      try {
        setData(await (await request(`setup-image?${new URLSearchParams({ det, ...(area ? { x0, x1, y0, y1 } : {}) })}`, controller.signal)).json());
        setProblem('');
      } catch (err) {
        if (!controller.signal.aborted) setProblem(err.message);
      }
    }, 150);
    return () => { controller.abort(); clearTimeout(timer); };
  }, [det, uid, area]);
  const measured = measuredCentre(last), column = det === 'saxs' ? shadowColumn(setup) : null;
  const { log, scale, limits } = look, cells = data && { rows: data.shape[0], cols: data.shape[1] };
  const full = cells && { x: [-0.5, cells.cols - 0.5], y: [cells.rows - 0.5, -0.5] }, seen = view.x && view.y ? view : full;
  const mark = JSON.stringify([saved, measured, column, proposal, cursor]);
  const drawn = useMemo(() => {
    if (!data) return null;
    const xs = data.z[0].map((_, i) => data.x0 + i * data.block + (data.block - 1) / 2), ys = data.z.map((_, j) => data.y0 + j * data.block + (data.block - 1) / 2);
    const shown = Math.max(0, ...data.z.map((r) => Math.max(...r)));
    const bounds = log ? [logFloor(shown || 10), shown > logFloor(shown || 10) ? shown : 10] : [0, shown || 1];
    const window = limits || bounds, floor = log && window[0] <= 0 ? bounds[0] : window[0];
    const saturated = data.z.flatMap((r, j) => r.flatMap((v, i) => (v >= SATURATED ? [[xs[i], ys[j]]] : [])));
    const marker = (p, color, symbol, size) => ({ type: 'scatter', mode: 'markers', x: [p[0]], y: [p[1]], hoverinfo: 'skip', showlegend: false, marker: { symbol, size, color, line: { color, width: 2 } } });
    return { bounds, window, traces: [
      { type: 'heatmap', x: xs, y: ys, z: colorValues(data.z, log, floor, null), customdata: data.z, colorscale: palettes[scale], showscale: false, zsmooth: false,
        hovertemplate: `Column %{x:.0f}, row %{y:.0f}: %{customdata} counts${data.block > 1 ? ' (largest of a block)' : ''}<extra></extra>`,
        zmin: log ? Math.log10(floor) : window[0], zmax: log ? Math.log10(window[1]) : window[1] },
      ...(saturated.length && saturated.length < 400 ? [{ type: 'scatter', mode: 'markers', x: saturated.map((p) => p[0]), y: saturated.map((p) => p[1]), hoverinfo: 'skip', showlegend: false, marker: { symbol: 'square-open', size: 7, color: '#ff2a2a' } }] : []),
      ...(proposal ? [marker(proposal, MARKS.proposal, 'cross-thin-open', 22)] : []),
      ...(cursor ? [marker(cursor, 'white', 'circle-open', 12)] : []),
    ] };
  }, [data, log, scale, limits, mark]);
  const layout = useMemo(() => ({
    uirevision: `${det}/${uid}`, dragmode: 'zoom', plot_bgcolor: MASKED, margin: { t: 6, r: 6, b: 24, l: 42 },
    xaxis: { range: seen?.x, showgrid: false, zeroline: false },
    yaxis: { range: seen?.y, showgrid: false, zeroline: false },
    shapes: [...(saved ? [line(MARKS.saved, 'solid', true, saved[0]), line(MARKS.saved, 'solid', false, saved[1])] : []),
      ...(measured ? [line(MARKS.measured, 'dash', true, measured[0]), line(MARKS.measured, 'dash', false, measured[1])] : []),
      ...(column == null ? [] : [line(MARKS.beamstop, 'dot', true, column)])],
  }), [det, uid, JSON.stringify(seen), mark]);
  const onView = (e) => setView((old) => {
    const next = { ...old };
    for (const axis of ['x', 'y']) {
      if (e[axis + 'axis.autorange']) delete next[axis];
      else if (Array.isArray(e[axis + 'axis.range'])) next[axis] = e[axis + 'axis.range'];
      else if (axis + 'axis.range[0]' in e) next[axis] = [e[axis + 'axis.range[0]'], e[axis + 'axis.range[1]']];
    }
    return JSON.stringify(old) === JSON.stringify(next) ? old : next;
  });
  if (!uid) return <p className="setup-empty">{problem || `No ${det.toUpperCase()} picture yet. Take a shot in step 10.`}</p>;
  if (!data) return <p className="setup-empty">{problem || 'Loading the picture…'} {problem && <button onClick={() => openRun(uid)}>Open it in Analysis</button>}</p>;
  const at = (p) => (p ? [Math.round(p[0]), Math.round(p[1])] : null);
  const valueAt = (p) => { const row = data.z[Math.round((p[1] - data.y0 - (data.block - 1) / 2) / data.block)]; return row?.[Math.round((p[0] - data.x0 - (data.block - 1) / 2) / data.block)]; };
  return <div className="setup-detector">
    <GestureCanvas view={seen} full={full} onNavigate={(next) => setView(next || {})} onCursor={setCursor} onPick={(p) => onPick(at(p))}>
      <Plot fill onView={onView} traces={drawn.traces} layout={layout} />
    </GestureCanvas>
    <div className="setup-legend">
      <p>
        {saved && <span style={{ color: MARKS.saved }}>━ saved direct beam {pixels(saved)}</span>}
        {measured && <span style={{ color: MARKS.measured }}>╍ measured direct beam {pixels(measured)}</span>}
        {column != null && <span style={{ color: MARKS.beamstop }}>┅ beamstop, from its position</span>}
        {!saved && !measured && <span>No direct beam saved or measured yet.</span>}
      </p>
      <details className="setup-range"><summary>Display range</summary>
        <Contrast bounds={drawn.bounds} window={drawn.window} log={log} scale={scale} set={look.setLimits} auto={!limits} setAuto={(on) => look.setLimits(on ? null : drawn.window)} />
      </details>
    </div>
    <p className="setup-cursor" role="status">
      {cursor ? `Cursor: column ${Math.round(cursor[0])}, row ${Math.round(cursor[1])}, ${valueAt(cursor) ?? '—'} counts` : 'Shift + click puts a cursor with its value. Hover for the value.'}
      {` · ${last.label ? `${last.label} · ` : ''}${last.exposure} s, attenuation ${factorName(last.attenuation)}, ${when(last.at)}`}
      {isDark(last) && <b className="setup-dark"> · Taken without beam: only a try-out.</b>}
      {' '}<button className="quiet-link" title="In the Analysis window, with the data reading login. All earlier pictures are there too" onClick={() => openRun(uid)}>Open in Analysis</button>
      {data.uid !== uid && <b className="danger"> · This picture is older than the last record: the worker could not read the new one.</b>}
      {data.block > 1 && ` · each cell is the largest of ${data.block} × ${data.block} pixels; zoom in for single pixels`}
      {` · largest count ${data.top} at ${pixels(data.top_at)}`}
      {data.top >= SATURATED && <b className="danger"> · The counter is full: the peak is higher than it shows (peak {rate(last.peak_rate)} counts/pixel/s at least).</b>}
    </p>
  </div>;
}
