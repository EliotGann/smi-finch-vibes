import React, { useState } from 'react';
import { ErrorText, Plot, download, useData } from './ui';
import { scanLabel } from './scans';

const PARTS = { I: 'SAXS and WAXS joined', saxs_I: 'SAXS only', waxs_I: 'WAXS only' };
const COLORS = ['#1f77b4', '#d62728', '#2ca02c', '#ff7f0e', '#9467bd', '#17becf', '#8c564b', '#e377c2', '#7f7f7f', '#bcbd22'];

function at(x, y, q) {
  let hi = x.findIndex((v) => v >= q);
  if (hi < 0 || (hi === 0 && x[0] > q)) return null;
  if (hi === 0) return y[0];
  if (y[hi] == null || y[hi - 1] == null) return null;
  return y[hi - 1] + ((y[hi] - y[hi - 1]) * (q - x[hi - 1])) / (x[hi] - x[hi - 1]);
}

function energyOf(axes = {}) {
  const key = ['energy_ev', 'energy_energy', 'energy'].find((k) => axes[k] != null);
  return key ? axes[key] : null;
}

// I(q) of the selected scans in one plot, processed here if needed. The results stay on this computer.
export default function IqCompare({ uids, rev, start, job, recipe, notify }) {
  const [part, setPart] = useState('I'), [mode, setMode] = useState('all'), [typed, setTyped] = useState(''), [offset, setOffset] = useState(0);
  const [log, setLog] = useState(true), [background, setBackground] = useState(''), [scale, setScale] = useState('1');
  const wanted = typed.split(/[\s,;]+/).map(Number).filter((e) => e >= 1000), several = mode === 'energies', each = mode === 'each' && uids.length === 1;
  // Curves appear as each scan is done, not only when all are.
  const begun = job?.state === 'running' ? job.stages?.filter((s) => s.stage.startsWith('Scan ')).length || 0 : 0;
  const found = useData('overlay', { uids, parts: true, summary_axes: true }, `${rev}:${begun}`);
  // Apart from the rest and a moment later, so that typing is not disturbed.
  const chosen = useData(several && wanted.length ? 'overlay' : null, { uids, parts: true, summary_axes: true, energies: wanted }, rev, 0, 600);
  const series = useData(each ? 'frame-curves' : null, { uid: uids[0], offset: 0 }, rev);
  const ready = uids.filter((u) => found.result?.[u]), missing = uids.filter((u) => !found.result?.[u]);
  const busy = job?.state === 'running', failures = job?.label === 'Reduction' && job.state !== 'running' ? job.result?.failures || {} : {};
  const energies = each ? series.result?.axes?.energy_ev || series.result?.axes?.energy_energy : null;
  const shown = each
    ? (series.result?.intensities || []).map((y, i) => ({ id: `image ${i + 1}`, x: series.result.q, y, label: energies ? `${Number(energies[i]).toFixed(1)} eV` : `image ${i + 1}` }))
    : several ? ready.flatMap((u, n) => (chosen.result?.[u]?.series || []).map((c, i, all) => ({ ...c, id: `${u} ${i}`,
      label: `${scanLabel(u)}, ${c.energy.toFixed(1)} eV`, color: COLORS[n % COLORS.length], fade: 1 - (.7 * i) / Math.max(1, all.length - 1) })))
    : ready.filter((u) => u !== background && found.result[u].parts?.[part]).map((u) => {
      const [low, high] = (found.result[u].ends || []).map(energyOf), kev = (e) => (e / 1000).toFixed(3);
      return { id: u, ...found.result[u].parts[part], label: `${scanLabel(u)}${!low ? '' : high - low > 1 ? `, ${kev(low)} to ${kev(high)} keV` : `, ${kev(low)} keV`}` };
    });
  const empty = mode !== 'all' ? null : background && found.result?.[background]?.parts?.[part];
  const factor = Number(scale.replace(',', '.'));
  const curves = shown.map((c, i) => ({ ...c, y: c.y.map((v, j) => {
    const below = empty ? at(empty.x, empty.y, c.x[j]) : 0;
    return v == null || below == null || !Number.isFinite(factor) ? null : (v - (empty ? factor * below : 0)) * 10 ** (offset * i);
  }) }));
  const without = mode !== 'all' ? [] : ready.filter((u) => u !== background && !found.result[u].parts?.[part]);
  async function process(list) {
    try {
      await start('reduce', { uids: list, geometry: 'transmission', settings: JSON.parse(recipe.transmission || '{}'), stage: false });
    } catch (err) {
      notify(err.message);
    }
  }
  function table() {
    const quote = (v) => `"${String(v).replaceAll('"', '""')}"`, rows = Math.max(...curves.map((c) => c.x.length));
    const lines = [curves.flatMap((c) => [quote(`q (1/nm) ${c.label}`), quote(`I ${c.label}`)]).join(',')];
    for (let i = 0; i < rows; i++) lines.push(curves.flatMap((c) => [c.x[i] ?? '', c.y[i] ?? '']).join(','));
    download(new Blob([lines.join('\n')], { type: 'text/csv' }), 'iq.csv');
  }
  return <section className="iq-compare" aria-label="Compare I(q)">
    <p>Select scans in the list: tick the boxes to have several. Their I(q) appear in one plot.</p>
    <ErrorText value={found.error || series.error || chosen.error} />
    {found.result && missing.length > 0 && <div className="actions">
      <button className="primary" disabled={busy} onClick={() => process(missing)}>Calculate I(q) of {missing.length === 1 ? 'this scan' : `${missing.length} scans`}</button>
      <small>{busy ? 'Working, see the bar at the top…' : `Not calculated yet: ${missing.slice(0, 4).map(scanLabel).join(', ')}${missing.length > 4 ? ` and ${missing.length - 4} more` : ''}. About 10 to 20 s each, for transmission. For grazing incidence, use Process.`}</small>
    </div>}
    {Object.entries(failures).filter(([u]) => uids.includes(u)).map(([u, why]) => <p key={u} role="alert">{scanLabel(u)}: {why}</p>)}
    {ready.length > 0 && <div className="actions">
      {ready.some((u) => found.result[u].images > 1) && <label>Show <select value={mode} onChange={(e) => setMode(e.target.value)}>
        <option value="all">one curve for each scan</option>
        {uids.length === 1 && <option value="each">each image of the scan{found.result[uids[0]]?.images > 32 ? ' (first 32)' : ''}</option>}
        <option value="energies">curves at chosen energies</option></select></label>}
      {several && <label>Energies (eV) <input type="text" inputMode="decimal" autoFocus placeholder="7100, 7112, 7130" value={typed} onChange={(e) => setTyped(e.target.value)} /></label>}
      {mode === 'all' && <label>Detector <select value={part} onChange={(e) => setPart(e.target.value)}>{Object.entries(PARTS).map(([k, text]) => <option key={k} value={k}>{text}</option>)}</select></label>}
      <label className="check"><input type="checkbox" checked={log} onChange={(e) => setLog(e.target.checked)} /> Log scales</label>
      <label>Shift curves apart <input type="range" min="0" max="1.5" step=".1" value={offset} onChange={(e) => setOffset(+e.target.value)} />{offset > 0 && ` × ${(10 ** offset).toFixed(1)} each`}</label>
      {mode === 'all' && ready.length > 1 && <label>Subtract <select value={background} onChange={(e) => setBackground(e.target.value)}><option value="">nothing</option>
        {ready.map((u) => <option key={u} value={u}>{scanLabel(u)}</option>)}</select></label>}
      {mode === 'all' && background && <label>times <input type="text" inputMode="decimal" size="5" aria-label="Background factor" aria-invalid={!Number.isFinite(factor)} value={scale} onChange={(e) => setScale(e.target.value)} /></label>}
    </div>}
    {without.length > 0 && <p role="status">No {part === 'waxs_I' ? 'WAXS' : part === 'saxs_I' ? 'SAXS' : ''} curve for {without.map(scanLabel).join(', ')}: that detector was not used, or nothing could be calculated.</p>}
    {several && wanted.length > 0 && chosen.result && !curves.length && <p role="status">These scans have no images at different energies.</p>}
    {several && curves.length > 0 && <small>The nearest measured energy is shown in each name. One colour for each scan, paler with energy.</small>}
    {curves.length > 0 && <>
      <Plot traces={curves.map((c, i) => ({ x: c.x, y: c.y, name: c.label, type: 'scatter', mode: 'lines',
        opacity: c.fade || 1, line: { color: c.color || (each ? `hsl(${240 - (240 * i) / Math.max(1, curves.length - 1)}, 75%, 42%)` : COLORS[i % COLORS.length]), width: 1.6 } }))}
        layout={{ height: 560, showlegend: true, legend: { orientation: 'h', y: -0.16 }, xaxis: { type: log ? 'log' : 'linear', title: { text: 'q (nm⁻¹)' } },
          yaxis: { type: log ? 'log' : 'linear', title: { text: offset ? 'Intensity (arbitrary units, shifted)' : 'Intensity (arbitrary units)' }, exponentformat: 'power' } }} />
      <div className="actions">
        <button onClick={table}>Download table (CSV)</button>
        <button onClick={(e) => window.Plotly.downloadImage(e.currentTarget.closest('.iq-compare').querySelector('.js-plotly-plot'), { format: 'png', width: 1600, height: 1000, filename: 'iq' })}>Download picture (PNG)</button>
        <small>Click a name below the plot to hide its curve. Drag to zoom, double-click for everything.</small>
      </div>
    </>}
  </section>;
}
