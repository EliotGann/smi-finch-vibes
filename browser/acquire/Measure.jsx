import React, { useState } from 'react';
import { details, hasPosition } from './sampleData';

const numbers = text => text.trim().split(/[\s,]+/).filter(Boolean).map(Number);
const duration = s => (s < 90 ? `${Math.round(s)} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`);

// Everyday measurements of bookmarked samples. The server builds and checks the queue items.
export default function Measure({ state, bookmarks, request }) {
  const { samples = [], marked, setMarked, mounted, holders = [] } = bookmarks;
  const [q, setQ] = useState('both'), [exposure, setExposure] = useState('1');
  const [series, setSeries] = useState(false), [arc, setArc] = useState('0, 20');
  const [here, setHere] = useState(false), [name, setName] = useState('');
  const [open, setOpen] = useState(true), [close, setClose] = useState(true);
  const [plan, setPlan] = useState(null), [notice, setNotice] = useState(''), [busy, setBusy] = useState(false);
  const chosen = marked.map(m => samples.find(s => s.id === m.id)).filter(Boolean);
  const onHolder = samples.filter(s => s.holder_id === mounted && hasPosition(s));
  const draft = {
    samples: here ? [] : chosen.map(s => ({ id: s.id, holder_id: s.holder_id, updated: s.updated, name: s.name, project: s.md?.project_name || '', metadata: details(s) })),
    here: here ? name : '', q, exposure: Number(exposure), arc: series && q !== 'saxs' ? numbers(arc) : [], open_shutter: open, close_shutter: close,
  };
  const key = JSON.stringify(draft), current = plan?.key === key ? plan : null;
  const problem = !state?.connected ? 'Waiting for the queue connection.'
    : here ? (name.trim() ? '' : 'Enter a name for this measurement.')
      : !chosen.length ? 'Check samples in the Bookmarks panel, or measure where the stage is now.'
        : chosen.some(s => s.holder_id !== mounted) ? 'Some checked samples are not on the mounted holder.'
          : chosen.some(s => !hasPosition(s)) ? 'Some checked samples have no position yet. Place them on the Camera page.' : '';
  async function send(submit) {
    setBusy(true);
    setNotice(submit ? 'Adding…' : 'Checking…');
    try {
      const reply = await (await request('measure', undefined, 'POST', { draft, submit })).json();
      setPlan(submit ? null : { ...reply, key });
      setNotice(submit ? reply.message : '');
    } catch (err) {
      setPlan(null);
      setNotice(submit ? `${err.message} Check the queue before trying again.` : err.message);
    } finally {
      setBusy(false);
    }
  }
  return <section className="measure" aria-label="Measure samples">
    <fieldset disabled={busy}>
      <legend>Samples</legend>
      <label className="choice"><input type="radio" checked={!here} onChange={() => setHere(false)} /> {chosen.length} checked in Bookmarks</label>
      {!here && <>
        <button type="button" disabled={!onHolder.length} onClick={() => setMarked(onHolder)}>
          Check all {onHolder.length} on {holders.find(h => h.id === mounted)?.name || 'the mounted holder'}</button>
        {chosen.length > 0 && <ol className="measure-samples">{chosen.map(s => <li key={s.id}>{s.name}
          <button type="button" aria-label={`Leave out ${s.name}`} onClick={() => setMarked(marked.filter(m => m.id !== s.id))}>×</button></li>)}</ol>}
      </>}
      <label className="choice"><input type="radio" checked={here} onChange={() => setHere(true)} /> Where the stage is now</label>
      {here && <label>Sample name <input aria-label="Name of this measurement" value={name} maxLength={128} onChange={e => setName(e.target.value)} /></label>}
    </fieldset>
    <fieldset disabled={busy}>
      <legend>Measurement</legend>
      <label>Detectors <select aria-label="Detectors" value={q} onChange={e => setQ(e.target.value)}>
        <option value="both">SAXS and WAXS</option><option value="saxs">SAXS</option><option value="waxs">WAXS</option></select></label>
      <label>Exposure (s) <input type="number" min="0" step="any" value={exposure} aria-label="Exposure of each image (s)" onChange={e => setExposure(e.target.value)} /></label>
      {q !== 'saxs' && <>
        <label className="choice"><input type="checkbox" checked={series} onChange={e => setSeries(e.target.checked)} /> Several WAXS arc angles</label>
        {series && <label>Arc angles (°) <input aria-label="Arc angles (°)" value={arc} onChange={e => setArc(e.target.value)} /></label>}
      </>}
      {q === 'both' && <small>Below about 15° the WAXS detector shadows part of the SAXS image.</small>}
    </fieldset>
    <fieldset disabled={busy}>
      <legend>Photon shutter</legend>
      <label className="choice"><input type="checkbox" checked={open} onChange={e => setOpen(e.target.checked)} /> Open before the first image</label>
      <label className="choice"><input type="checkbox" checked={close} onChange={e => setClose(e.target.checked)} /> Close after the last</label>
    </fieldset>
    <div className="actions">
      <button disabled={busy || Boolean(problem)} onClick={() => send(false)}>Check the plan</button>
      <button disabled={busy || Boolean(problem) || !current} onClick={() => send(true)}>Add to queue</button>
      {problem && <small>{problem}</small>}
    </div>
    {current && <div className="measure-plan" role="status">
      <strong>{current.runs} {current.runs === 1 ? 'scan' : 'scans'}, {current.images} {current.images === 1 ? 'exposure' : 'exposures'}</strong>
      {' '}· {duration(current.seconds)} of exposure, plus moves and readout
      <ol>{current.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
      {current.warnings.map(w => <p key={w} role="alert">{w}</p>)}
    </div>}
    <output role="status">{notice}</output>
  </section>;
}
