import React, { useEffect, useState } from 'react';
import { usePassing } from './usePassing';
import { duration } from './QueueBar';
import { usePoll } from './app';
import { FIRST, STARTS, imagesOf, problemOf, startOf, upgraded, wire } from './changes';
import MeasureChanges from './MeasureChanges';
import { details, hasPosition, poseOf } from './sampleData';

const stored = (key, otherwise) => { try { return JSON.parse(localStorage.getItem(key)) || otherwise; } catch { return otherwise; } };

// The settings stay for the next holder and the next visit; named ones can be kept next to them.
function useSettings() {
  const [settings, setSettings] = useState(() => upgraded(stored('smi.measure', {})));
  const [saved, setSaved] = useState(() => Object.fromEntries(Object.entries(stored('smi.recipes', {})).map(([k, v]) => [k, upgraded(v)])));
  useEffect(() => localStorage.setItem('smi.measure', JSON.stringify(settings)), [settings]);
  useEffect(() => localStorage.setItem('smi.recipes', JSON.stringify(saved)), [saved]);
  return [settings, (change) => setSettings((s) => ({ ...s, ...change })), saved, setSaved];
}

// An exposure time in the spreadsheet belongs to its sample.
function ownExposure(sample) {
  const [, value] = Object.entries(details(sample)).find(([k]) => /^exposure\b/i.test(k)) || [];
  return +value > 0 ? +value : null;
}

function Recipes({ settings, set, saved, setSaved }) {
  const [name, setName] = useState(null);
  const same = Object.keys(saved).find(k => JSON.stringify(saved[k]) === JSON.stringify(settings)) || '';
  return <div className="recipes">
    <label title="Settings you saved earlier, to use again">Saved settings <select value={same} onChange={e => e.target.value && set(saved[e.target.value])}>
      <option value="">{Object.keys(saved).length ? 'Choose…' : 'None yet'}</option>{Object.keys(saved).map(k => <option key={k}>{k}</option>)}</select></label>
    {same ? <button type="button" onClick={() => window.confirm(`Delete the saved settings “${same}”?`) && setSaved(({ [same]: _, ...rest }) => rest)}>Delete “{same}”</button>
      : name === null ? <button type="button" onClick={() => setName('')}>Save these settings…</button> : <>
        <input autoFocus aria-label="Name for these settings" placeholder="Such as: Fe edge, SAXS" value={name} maxLength={60} onChange={e => setName(e.target.value)} />
        <button type="button" disabled={!name.trim()} onClick={() => { setSaved({ ...saved, [name.trim()]: settings }); setName(null); }}>Save</button>
        <button type="button" onClick={() => setName(null)}>Cancel</button></>}
  </div>;
}

// Everyday measurements of listed samples. The server builds and checks the queue items.
export default function Measure({ state, bookmarks, request }) {
  const { samples = [], marked, setMarked, mounted, holders = [] } = bookmarks;
  const [settings, set, saved, setSaved] = useSettings();
  const { q, exposure, on, open, close } = settings;
  const [here, setHere] = useState(false), [name, setName] = useState('');
  const [status] = usePoll('beamline-status', 5000), heater = Number.isFinite(status?.linkam?.temperature);
  const [plan, setPlan] = useState(null), [notice, setNotice] = usePassing(), [busy, setBusy] = useState(false);
  const chosen = marked.map(m => samples.find(s => s.id === m.id)).filter(Boolean);
  const onHolder = samples.filter(s => s.holder_id === mounted && hasPosition(s));
  const timed = chosen.filter(ownExposure).length;
  const draft = {
    samples: here ? [] : chosen.map(s => ({ id: s.id, holder_id: s.holder_id, updated: s.updated, name: s.name, project: s.md?.project_name || '', metadata: details(s), exposure: ownExposure(s),
      ...(hasPosition(s) ? { at: [poseOf(s).piezo_x, poseOf(s).piezo_y] } : {}) })),
    here: here ? name : '', q, exposure: Number(exposure), open_shutter: open, close_shutter: close, ...wire(settings) };
  const fresh = state?.capabilities?.fresh_spots, counts = imagesOf(settings);
  const caps = { align: state?.capabilities?.plans?.includes('align_sample') };
  const stage = holders.find(h => h.id === mounted)?.name;
  const strays = !here && chosen.some(s => s.holder_id !== mounted), loose = !here && chosen.some(s => !s.holder_id);
  // Other bars with samples that have positions: they can be planned now and are measured one bar after the other.
  const others = holders.filter(h => h.id !== mounted).map(h => ({ ...h, placed: samples.filter(s => s.holder_id === h.id && hasPosition(s)) })).filter(h => h.placed.length);
  const bars = new Set(chosen.map(s => s.holder_id)).size, exchanger = state?.capabilities?.plans?.includes('exchange_holder');
  const key = JSON.stringify(draft), current = plan?.key === key ? plan : null;
  const problem = !state?.connected ? 'Waiting for the queue connection.'
    : here ? (!name.trim() ? 'Enter a name for this measurement.' : on.includes('incidence') || settings.beside ? 'Incidence angles and backgrounds need samples from the list.' : problemOf(settings))
      : !chosen.length ? 'Choose samples first, or measure where the stage is now.'
        : loose ? 'Some of these samples are on no bar or holder.'
          : chosen.some(s => !hasPosition(s)) ? 'Some checked samples have no position yet. Place them on the Camera page.'
            : on.includes('incidence') && settings.align !== 'no' && !caps.align ? 'Aligning in the queue needs an update of the beamline software. Choose “no, use the saved angles”, or ask staff.' : problemOf(settings);
  // Nothing else waits, so what starts is the plan on this page.
  const canStart = state?.idle && !state.count && !state.running_uid && open && state.queue_enabled;
  async function send(submit, start) {
    if (submit && current?.ask?.length && !window.confirm(`${current.ask.join('.\n\n')}.\n\nMeasure anyway?`)) return;
    setBusy(true);
    setNotice(submit ? 'Adding…' : 'Checking…');
    try {
      const reply = await (await request('measure', undefined, 'POST', { draft, submit, start })).json();
      setPlan(submit ? null : { ...reply, key });
      setNotice(submit ? reply.message : '');
    } catch (err) {
      setPlan(null);
      setNotice(submit ? `${err.message} Check the queue before trying again.` : err.message);
    } finally {
      setBusy(false);
    }
  }
  return <div className="measure-room"><section className="measure" aria-label="Measure samples">
    <fieldset disabled={busy}>
      <legend>Samples</legend>
      <label className="choice"><input type="radio" checked={!here} onChange={() => setHere(false)} /> {!chosen.length ? 'Samples from the list' : chosen.length === 1 ? '1 sample from the list' : `${chosen.length} samples from the list`}</label>
      {!here && <>
        <button type="button" className={strays || !chosen.length ? 'primary' : ''} disabled={!onHolder.length || (chosen.length === onHolder.length && !strays)} onClick={() => setMarked(onHolder)}>
          {strays ? 'Use instead' : 'Choose'} all {onHolder.length} placed on {stage || 'the bar or holder on the stage'}</button>
        {others.map(h => { const have = h.placed.every(s => marked.some(m => m.id === s.id)); return <button type="button" key={h.id} disabled={have}
          title={exchanger ? 'The sample exchanger brings it' : 'The queue stops when the bar has to be changed'} onClick={() => setMarked([...marked, ...h.placed.filter(s => !marked.some(m => m.id === s.id))])}>Also all {h.placed.length} on {h.name}</button>; })}
        {strays && !loose && <small role="status">{bars > 1 ? `Samples on ${bars} bars. ` : 'These are not on the bar that is on the stage. '}{exchanger ? 'The sample exchanger changes them.' : 'The queue stops when the bar has to be changed, and waits for you.'}</small>}
        {!onHolder.length && <small>{!stage ? 'First say which bar or holder is on the stage: open Samples, then the bar or holder.' : `No sample on ${stage} has a position yet. Place them on the Camera page.`}</small>}
        {chosen.some(s => s.md?.to_confirm) && <small role="status">◐ {chosen.filter(s => s.md?.to_confirm).length} positions were worked out and not yet confirmed. Look at them on the camera first, or the scan may miss the film.</small>}
        {chosen.length > 0 && <ol className="measure-samples">{chosen.map(s => <li key={s.id} className={s.holder_id === mounted ? '' : 'stray'}>{s.name}{s.holder_id !== mounted && ` (on ${s.holder || 'no holder'})`}
          <button type="button" aria-label={`Leave out ${s.name}`} onClick={() => setMarked(marked.filter(m => m.id !== s.id))}>×</button></li>)}</ol>}
      </>}
      <label className="choice"><input type="radio" checked={here} onChange={() => setHere(true)} /> Only where the stage is now (nothing moves)</label>
      {here && <label>Sample name <input aria-label="Name of this measurement" value={name} maxLength={128} onChange={e => setName(e.target.value)} /></label>}
    </fieldset>
    <fieldset disabled={busy}>
      <legend>Measurement</legend>
      <Recipes {...{ settings, set, saved, setSaved }} />
      <label>At each sample <select aria-label="At each sample" value={startOf(on)} onChange={e => set({ on: STARTS[e.target.value][1], ...(e.target.value !== 'image' && q === 'saxs' && STARTS[e.target.value][1].includes('arc') ? { q: 'both' } : {}) })}>
        {!startOf(on) && <option value="">A combination, as ticked below</option>}
        {Object.entries(STARTS).map(([k, [text]]) => <option key={k} value={k} disabled={(k === 'temperature' && !heater) || (k === 'incidence' && here)}
          title={k === 'temperature' && !heater ? 'The heating stage (Linkam) is not connected.' : undefined}>{text}{k === 'temperature' && !heater ? ' (heating stage not connected)' : ''}</option>)}</select></label>
      <label title="SAXS looks at small angles with the far detector, WAXS at wide angles with the near one">Detectors <select aria-label="Detectors" value={q} onChange={e => set({ q: e.target.value })}>
        <option value="both">SAXS and WAXS</option><option value="saxs">SAXS (pil2M, small angles)</option><option value="waxs">WAXS (pil900KW, wide angles)</option></select></label>
      <label title="How long each image is exposed, in seconds">Exposure of each image <input type="number" min="0" step="any" value={exposure} aria-label="Exposure of each image (s)" onChange={e => set({ exposure: e.target.value })} /> s</label>
      {!here && timed > 0 && <small>{timed === chosen.length ? 'All samples have' : `${timed} of ${chosen.length} samples have`} their own exposure time from the spreadsheet, and that is used.</small>}
      <MeasureChanges s={settings} set={set} {...{ caps, heater, here, fresh }} />
      {counts?.length > 1 && <small role="status">{counts.join(' × ')} = <b>{counts.reduce((a, b) => a * b)} images</b> of each sample</small>}
      <details className="more"><summary>Background, names{(settings.beside || settings.suffix) && ' (in use)'}</summary>
        <label className="choice" title="The same measurement again on an empty place next to each sample. Its name ends in _bkg"><input type="checkbox" checked={settings.beside} disabled={here} onChange={e => set({ beside: e.target.checked })} /> Also a background beside each sample</label>
        {settings.beside && <div className="sizes"><label><input type="number" step="any" aria-label="Background beside in X (µm)" value={settings.besideX} onChange={e => set({ besideX: e.target.value })} /> µm in X</label>
          <label>and <input type="number" step="any" aria-label="Background beside in Y (µm)" value={settings.besideY} onChange={e => set({ besideY: e.target.value })} /> µm in Y</label></div>}
        <label title="Such as _run2, to tell a repeat from the first time">Add to every name <input aria-label="Add to every name" maxLength={60} placeholder="_run2" value={settings.suffix} onChange={e => set({ suffix: e.target.value })} /></label>
      </details>
      <span className="shutter-choice" title="The shutter that lets the X-ray beam through to the sample">Photon shutter:
        <label className="choice"><input type="checkbox" checked={open} onChange={e => set({ open: e.target.checked })} /> open first</label>
        <label className="choice"><input type="checkbox" checked={close} onChange={e => set({ close: e.target.checked })} /> close at the end</label></span>
      {q === 'both' && <small>Below about 15° the WAXS detector shadows part of the SAXS image.</small>}
    </fieldset>
    <div className="outcome">
    <div className="actions">
      {!current && <button className="primary" disabled={busy || Boolean(problem)} onClick={() => send(false)}>Check the plan</button>}
      {problem && <small role="status">{problem}</small>}
    </div>
    {current && !problem && <div className="measure-plan" role="status">
      <strong>{current.runs} {current.runs === 1 ? 'scan' : 'scans'}, {current.images} {current.images === 1 ? 'image' : 'images'}</strong>
      {' '}· at least {duration(current.seconds)}, plus moves and readout
      {current.warnings.map(w => <p key={w} role="alert">{w}</p>)}
      <div className="actions">
        {canStart && <button className="primary" disabled={busy} onClick={() => send(true, true)}>Add and start now</button>}
        <button className={canStart ? '' : 'primary'} disabled={busy} onClick={() => send(true)}>Add {current.runs === 1 ? 'this scan' : `these ${current.runs} scans`} to the queue</button></div>
      <ol>{current.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
      {current.notes?.length > 0 && <ul className="notes">{current.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
    </div>}
    <output role="status">{notice}</output>
    </div>
  </section></div>;
}
