import React, { useEffect, useState } from 'react';
import { ErrorText, Plot, download, useData } from './ui';
import { known, linkText, links, measured, scanLabel } from './scans';
import Backgrounds from './Backgrounds';
import { seconds, words } from './estimate';

const PARTS = { I: 'SAXS and WAXS joined', saxs_I: 'SAXS only', waxs_I: 'WAXS only' };
// Told apart also by people who see no red or green (Okabe and Ito), and by their dashes in black and white.
const COLORS = ['#0072b2', '#d55e00', '#009e73', '#cc79a7', '#000000', '#e69f00', '#56b4e9'];
const DASHES = ['solid', 'dash', 'dot', 'dashdot', 'longdash'];

const estimate = (uids) => words(seconds(uids.map((u) => known.get(u))));
const kept = () => { try { return JSON.parse(sessionStorage.getItem('smi.iq')) || {}; } catch { return {}; } };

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
export default function IqCompare({ uids, rev, start, job, recipe, notify, changed = () => {} }) {
  const [view, setView] = useState(() => ({ part: 'I', mode: 'all', typed: '', offset: 0, log: true, background: '', scale: '1', raw: false, connected: true, ...kept() }));
  const [from, setFrom] = useState(0), [every, setEvery] = useState(1);
  const { part, mode, typed, offset, log, scale } = view, background = uids.includes(view.background) ? view.background : '';
  const set = (key) => (value) => setView((v) => ({ ...v, [key]: value }));
  const [setPart, setMode, setTyped, setOffset, setLog, setBackground, setScale] = ['part', 'mode', 'typed', 'offset', 'log', 'background', 'scale'].map(set);
  const [saved, setSaved] = useState('');
  useEffect(() => sessionStorage.setItem('smi.iq', JSON.stringify(view)), [view]);
  useEffect(() => { setFrom(0); setEvery(1); }, [uids[0]]);
  const wanted = typed.split(/[\s,;]+/).map(Number).filter((e) => e >= 1000), several = mode === 'energies', each = mode === 'each' && uids.length === 1;
  // Curves appear as each scan is done, not only when all are.
  const begun = job?.state === 'running' ? job.stages?.filter((s) => s.stage.startsWith('Scan ')).length || 0 : 0;
  const joined = view.connected && mode === 'all', raw = view.raw && mode === 'all';
  const asked = [...new Set([...uids, ...(joined ? uids.map((u) => links.get(u)?.reference).filter(Boolean) : [])])];
  const found = useData('overlay', { uids: asked, parts: true, summary_axes: true, ...(raw ? { raw: true, part } : {}) }, `${rev}:${begun}`);
  // Apart from the rest and a moment later, so that typing is not disturbed.
  const chosen = useData(several && wanted.length ? 'overlay' : null, { uids, parts: true, summary_axes: true, energies: wanted }, rev, 0, 600);
  const series = useData(each ? 'frame-curves' : null, { uid: uids[0], offset: from, step: every }, rev);
  const ready = uids.filter((u) => found.result?.[u]), notReady = asked.filter((u) => !found.result?.[u]);
  const noImages = notReady.filter((u) => known.get(u)?.detectors != null && !/SAXS|WAXS/.test(measured(known.get(u).detectors))), missing = notReady.filter((u) => !noImages.includes(u));
  const busy = job?.state === 'running', failures = job?.label === 'Reduction' && job.state !== 'running' ? job.result?.failures || {} : {};
  const energies = each ? series.result?.axes?.energy_ev || series.result?.axes?.energy_energy : null;
  const shown = each
    ? (series.result?.intensities || []).map((y, i) => ({ id: `image ${series.result.indices[i] + 1}`, x: series.result.q, y, label: series.result.labels?.[i] ? `image ${series.result.indices[i] + 1}: ${series.result.labels[i]}` : energies ? `${Number(energies[i]).toFixed(1)} eV` : `image ${series.result.indices[i] + 1}` }))
    : several ? ready.flatMap((u, n) => (chosen.result?.[u]?.series || []).map((c, i, all) => ({ ...c, id: `${u} ${i}`,
      label: `${scanLabel(u)}, ${c.energy.toFixed(1)} eV`, ...(ready.length > 1 ? { color: COLORS[n % COLORS.length], fade: 1 - (.7 * i) / Math.max(1, all.length - 1) } : {}) })))
    : ready.filter((u) => u !== background && found.result[u].parts?.[part]).flatMap((u) => {
      const [low, high] = (found.result[u].ends || []).map(energyOf), kev = (e) => e.toFixed(1);
      const name = `${scanLabel(u)}${found.result[u].merged ? `, ${found.result[u].merged}` : !low ? '' : high - low > 1 ? `, ${kev(low)} to ${kev(high)} eV` : `, ${kev(low)} eV`}${linkText(u) === 'is a background' ? ' (a background)' : ''}`;
      return raw && Object.keys(found.result[u].images || {}).length
        ? Object.entries(found.result[u].images).map(([image, line]) => ({ id: u, ...line, label: `${scanLabel(u)} ${image}` }))
        : [{ id: u, ...found.result[u].parts[part], label: name }];
    });
  const empty = mode !== 'all' ? null : background && found.result?.[background]?.parts?.[part];
  const factor = Number(scale.replace(',', '.'));
  // A connected background is subtracted by its own factor; the one chosen below only for scans that have none.
  const curves = shown.map((c, i) => {
    const link = joined ? links.get(c.id) : null, own = link ? found.result?.[link.reference]?.parts?.[part] : empty, f = link ? link.factor : factor;
    return { ...c, ...(link && own ? { label: `${c.label}, minus ${f} × ${link.reference_name || 'its background'}` } : {}), y: c.y.map((v, j) => {
      const below = own ? at(own.x, own.y, c.x[j]) : 0;
      return v == null || below == null || !Number.isFinite(f) ? null : (v - (own ? f * below : 0)) * 10 ** (offset * i);
    }) };
  });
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
    setSaved('Saved iq.csv in the downloads of this browser.');
  }
  return <section className="iq-compare" aria-label="Compare I(q)">
    {!uids.length && <p>Select scans in the list: tick the boxes to have several. Their I(q) appear in one plot.</p>}
    {uids.length > 0 && !found.result && !found.error && <p role="status" className="working">Reading the curves of {uids.length === 1 ? 'this scan' : `${uids.length} scans`}…</p>}
    <ErrorText value={found.error || series.error || chosen.error} />
    {found.result && missing.length > 0 && <div className="actions">
      <button className="primary" disabled={busy} onClick={() => process(missing)}>Calculate I(q) of {missing.length === 1 ? 'this scan' : `${missing.length} scans`}</button>
      <small>{busy ? 'Working, see the bar at the top…' : `Not calculated yet: ${missing.slice(0, 4).map(scanLabel).join(', ')}${missing.length > 4 ? ` and ${missing.length - 4} more` : ''}. About ${estimate(missing)} in all, for transmission. For grazing incidence, use Process.`}</small>
    </div>}
    {found.result && noImages.length > 0 && <p role="status">No SAXS or WAXS images in {noImages.map(scanLabel).join(', ')}. That is not an error: there is nothing to calculate, for example in an alignment.</p>}
    {Object.entries(failures).filter(([u]) => uids.includes(u)).map(([u, why]) => <p key={u} role="alert">{scanLabel(u)}: {why}</p>)}
    {ready.length > 0 && <div className="actions">
      {mode === 'all' && ready.some((u) => found.result[u].images > 1) && <fieldset className="splice">
        <legend>Curve of a scan</legend>
        <label><input type="radio" name="iq-splice" checked={!view.raw} onChange={() => set('raw')(false)} /> spliced</label>
        <label><input type="radio" name="iq-splice" checked={view.raw} onChange={() => set('raw')(true)} /> the single images, not spliced</label>
      </fieldset>}
      {ready.some((u) => found.result[u].images > 1) && <label>Show <select value={mode} onChange={(e) => setMode(e.target.value)}>
        <option value="all">one curve for each scan</option>
        {uids.length === 1 && <option value="each">each image, or every 10th or so</option>}
        <option value="energies">curves at chosen energies</option></select></label>}
      {each && series.result?.total > 32 && <span className="actions">
        <label>Every <select value={every} onChange={(e) => { setEvery(+e.target.value); setFrom(0); }}>{[1, 2, 5, 10, 20, 50].map((n) => <option key={n} value={n}>{n === 1 ? 'image' : `${n}th image`}</option>)}</select></label>
        <button disabled={!from} onClick={() => setFrom(Math.max(0, from - 32 * every))}>Earlier images</button>
        <button disabled={from + 32 * every >= series.result.total} onClick={() => setFrom(from + 32 * every)}>Later images</button>
        <small>{series.result.indices.length} of {series.result.total} images: {series.result.indices[0] + 1} to {series.result.indices.at(-1) + 1}. The plot shows 32 curves at a time.</small>
      </span>}
      {several && <label>Energies (eV) <input type="text" inputMode="decimal" autoFocus placeholder="7100, 7112, 7130" value={typed} onChange={(e) => setTyped(e.target.value)} /></label>}
      {mode === 'all' && <label>Detector <select value={part} onChange={(e) => setPart(e.target.value)}>{Object.entries(PARTS).map(([k, text]) => <option key={k} value={k}>{text}</option>)}</select></label>}
      {joined && uids.some((u) => links.has(u)) && <label className="check"><input type="checkbox" checked={view.connected} onChange={(e) => set('connected')(e.target.checked)} /> Subtract the connected backgrounds</label>}
      <label className="check"><input type="checkbox" checked={log} onChange={(e) => setLog(e.target.checked)} /> Log scales</label>
      <label>Shift curves apart <input type="range" min="0" max="1.5" step=".1" value={offset} onChange={(e) => setOffset(+e.target.value)} />{offset > 0 && ` × ${(10 ** offset).toFixed(1)} each`}</label>
      {mode === 'all' && ready.length > 1 && <label>Subtract <select value={background} onChange={(e) => setBackground(e.target.value)}><option value="">nothing</option>
        {ready.map((u) => <option key={u} value={u}>{scanLabel(u)}</option>)}</select></label>}
      {mode === 'all' && background && <label>times <input type="text" inputMode="decimal" size="5" aria-label="Background factor" aria-invalid={!Number.isFinite(factor)} value={scale} onChange={(e) => setScale(e.target.value)} /></label>}
    </div>}
    {uids.length > 0 && <Backgrounds uids={uids} changed={changed} />}
    {without.length > 0 && <p role="status">No {part === 'waxs_I' ? 'WAXS' : part === 'saxs_I' ? 'SAXS' : ''} curve for {without.map(scanLabel).join(', ')}: that detector was not used, or nothing could be calculated.</p>}
    {several && wanted.length > 0 && chosen.result && !curves.length && <p role="status">These scans have no images at different energies.</p>}
    {several && curves.length > 0 && <small>The nearest measured energy is shown in each name. {ready.length > 1 && 'One colour for each scan, paler with energy.'}</small>}
    {curves.length > 0 && <>
      <Plot traces={curves.map((c, i) => ({ x: c.x, y: c.y, name: c.label, type: 'scatter', mode: 'lines',
        opacity: c.fade || 1, line: { color: c.color || (each ? `hsl(${240 - (240 * i) / Math.max(1, curves.length - 1)}, 75%, 42%)` : COLORS[i % COLORS.length]), width: 1.8, ...(each || c.fade ? {} : { dash: DASHES[i % DASHES.length] }) } }))}
        layout={{ height: 560, showlegend: true, legend: { orientation: 'h', y: -0.16 }, xaxis: { type: log ? 'log' : 'linear', title: { text: 'q (nm⁻¹)' } },
          yaxis: { type: log ? 'log' : 'linear', title: { text: `Intensity (${series.result?.unit || (ready[0] && found.result[ready[0]].unit) || 'arbitrary units'}${offset ? ', shifted' : ''}${joined && uids.some((u) => links.has(u)) ? ', backgrounds subtracted' : ''}${empty ? `, minus ${factor} × #${known.get(background)?.scan_id ?? 'background'}` : ''})` } } }} />
      <div className="actions">
        <button onClick={table}>Download table (CSV)</button>
        <button onClick={(e) => window.Plotly.downloadImage(e.currentTarget.closest('.iq-compare').querySelector('.js-plotly-plot'), { format: 'png', width: 1600, height: 1000, filename: 'iq' }).then(() => setSaved('Saved iq.png in the downloads of this browser.'))}>Download picture (PNG)</button>
        {saved && <small role="status">{saved}</small>}
        <small>Click a name below the plot to hide its curve. Drag to zoom, double-click for everything.</small>
      </div>
    </>}
  </section>;
}
