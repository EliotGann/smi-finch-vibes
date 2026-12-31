import React, { useEffect, useState } from 'react';
import { usePassing } from './usePassing';
import { EDGES, edgeName, energyCount, regionsAt } from './edges';
import { duration } from './QueueBar';
import { usePoll } from './app';
import { details, hasPosition, poseOf } from './sampleData';

const numbers = text => text.trim().split(/[\s,;]+/).filter(Boolean).map(Number);
const KINDS = { image: 'One image', arc: 'Images at several WAXS angles', energy: 'Energy scan across an absorption edge', temperature: 'Images at several temperatures' };
const FIRST = { kind: 'image', q: 'both', exposure: '1', arc: '0, 20', temps: '30, 60, 90', soak: '120', edge: 'Fe K', regions: regionsAt(EDGES['Fe K']), count: 80, back: true, order: 'alternate', repeat: false, spots: false, spotsX: '200', spotsY: '200', open: true, close: true };
const stored = (key, otherwise) => { try { return JSON.parse(localStorage.getItem(key)) || otherwise; } catch { return otherwise; } };

function Regions({ value, change }) {
  const set = (i, key, text) => change({ ...value, rows: value.rows.map((r, j) => (i === j ? { ...r, [key]: text } : r)) });
  return <div className="regions">
    <label>From <input type="number" step="any" aria-label="First energy (eV)" value={value.from} onChange={e => change({ ...value, from: e.target.value })} /> eV</label>
    {value.rows.map((r, i) => <div key={i}>
      <label>to <input type="number" step="any" aria-label={`End of region ${i + 1} (eV)`} value={r.to} onChange={e => set(i, 'to', e.target.value)} /> eV</label>
      <label>every <input type="number" step="any" min="0" aria-label={`Step in region ${i + 1} (eV)`} value={r.step} onChange={e => set(i, 'step', e.target.value)} /> eV</label>
      {value.rows.length > 1 && <button type="button" aria-label={`Remove region ${i + 1}`} onClick={() => change({ ...value, rows: value.rows.filter((_, j) => j !== i) })}>×</button>}
    </div>)}
    {value.rows.length < 10 && <button type="button" onClick={() => change({ ...value, rows: [...value.rows, { to: String(+value.rows.at(-1).to + 50), step: value.rows.at(-1).step }] })}>Add a region</button>}
  </div>;
}

// The settings stay for the next holder and the next visit; named ones can be kept next to them.
function useSettings() {
  const [settings, setSettings] = useState(() => ({ ...FIRST, ...stored('smi.measure', {}) })), [saved, setSaved] = useState(() => stored('smi.recipes', {}));
  useEffect(() => localStorage.setItem('smi.measure', JSON.stringify(settings)), [settings]);
  useEffect(() => localStorage.setItem('smi.recipes', JSON.stringify(saved)), [saved]);
  return [settings, change => setSettings(s => ({ ...s, ...change })), saved, setSaved];
}

function Recipes({ settings, set, saved, setSaved }) {
  const [name, setName] = useState(null);
  const same = Object.keys(saved).find(k => JSON.stringify(saved[k]) === JSON.stringify(settings)) || '';
  return <div className="recipes">
    <label title="Settings you saved earlier, to use again">Saved settings <select value={same} onChange={e => e.target.value && set(saved[e.target.value])}>
      <option value="">{Object.keys(saved).length ? 'Choose…' : 'None yet'}</option>{Object.keys(saved).map(k => <option key={k}>{k}</option>)}</select></label>}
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
  const { kind, q, exposure, arc, temps, soak, edge, regions, count, back, order, repeat, spots, spotsX, spotsY, open, close } = settings;
  const [here, setHere] = useState(false), [name, setName] = useState('');
  const [status] = usePoll('beamline-status', 5000), heater = Number.isFinite(status?.linkam?.temperature);
  const [plan, setPlan] = useState(null), [notice, setNotice] = usePassing(), [busy, setBusy] = useState(false);
  const chosen = marked.map(m => samples.find(s => s.id === m.id)).filter(Boolean);
  const onHolder = samples.filter(s => s.holder_id === mounted && hasPosition(s));
  const draft = {
    samples: here ? [] : chosen.map(s => ({ id: s.id, holder_id: s.holder_id, updated: s.updated, name: s.name, project: s.md?.project_name || '', metadata: details(s),
      ...(kind === 'energy' && spots && hasPosition(s) ? { at: [poseOf(s).piezo_x, poseOf(s).piezo_y] } : {}) })),
    here: here ? name : '', q, exposure: Number(exposure), arc: kind === 'arc' && q !== 'saxs' ? numbers(arc) : [], open_shutter: open, close_shutter: close,
    ...(kind === 'temperature' ? { temperatures: numbers(temps), soak: Number(soak) } : {}),
    ...(kind === 'energy' ? { energy: { boundaries: [regions.from, ...regions.rows.map(r => r.to)].map(Number), steps: regions.rows.map(r => +r.step) }, energy_back: back,
      energy_order: order, energy_repeat: repeat, spots: spots ? [+spotsX, +spotsY] : null } : {}),
  };
  const fresh = state?.capabilities?.fresh_spots;
  const stage = holders.find(h => h.id === mounted)?.name;
  const strays = !here && chosen.some(s => s.holder_id !== mounted);
  const bounds = draft.energy?.boundaries;
  const key = JSON.stringify(draft), current = plan?.key === key ? plan : null;
  const problem = !state?.connected ? 'Waiting for the queue connection.'
    : here ? (name.trim() ? '' : 'Enter a name for this measurement.')
      : !chosen.length ? 'Choose samples first, or measure where the stage is now.'
        : strays ? 'Some of these samples are not on the bar or holder that is on the stage.'
          : chosen.some(s => !hasPosition(s)) ? 'Some checked samples have no position yet. Place them on the Camera page.'
            : !(+exposure > 0) ? 'Enter an exposure time above 0 s.'
              : kind === 'temperature' && !(draft.temperatures.length && draft.temperatures.every(Number.isFinite)) ? 'Enter the temperatures in °C, such as 30, 60, 90.'
              : kind === 'temperature' && !(draft.soak >= 0) ? 'Enter the waiting time in seconds, or 0.'
              : bounds?.some((b, i) => i && !(b > bounds[i - 1])) ? 'Each energy region must end above the one before.'
                : draft.energy?.steps.some(s => !(s > 0)) ? 'Enter an energy step above 0 eV.'
                  : draft.spots && !(draft.spots.every(v => v >= 0) && Math.max(...draft.spots) > 0) ? 'Enter the area for the spots.' : '';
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
  return <section className="measure" aria-label="Measure samples">
    <fieldset disabled={busy}>
      <legend>Samples</legend>
      <label className="choice"><input type="radio" checked={!here} onChange={() => setHere(false)} /> {!chosen.length ? 'Samples from the list' : chosen.length === 1 ? '1 sample from the list' : `${chosen.length} samples from the list`}</label>
      {!here && <>
        {<button type="button" className={strays || !chosen.length ? 'primary' : ''} disabled={!onHolder.length || (chosen.length === onHolder.length && !strays)} onClick={() => setMarked(onHolder)}>
          {strays ? 'Use instead' : 'Choose'} all {onHolder.length} placed on {stage || 'the bar or holder on the stage'}</button>}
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
      <label>At each sample <select aria-label="At each sample" value={kind} onChange={e => set({ kind: e.target.value, ...(e.target.value === 'arc' && q === 'saxs' ? { q: 'both' } : {}) })}>
        {Object.entries(KINDS).map(([k, text]) => <option key={k} value={k} disabled={k === 'temperature' && !heater && kind !== k}
          title={k === 'temperature' && !heater ? 'The heating stage (Linkam) is not connected.' : undefined}>{text}{k === 'temperature' && !heater ? ' (heating stage not connected)' : ''}</option>)}</select></label>
      <label title="SAXS looks at small angles with the far detector, WAXS at wide angles with the near one">Detectors <select aria-label="Detectors" value={q} onChange={e => set({ q: e.target.value })}>
        <option value="both">SAXS and WAXS</option>{kind !== 'arc' && <option value="saxs">SAXS (pil2M, small angles)</option>}<option value="waxs">WAXS (pil900KW, wide angles)</option></select></label>
      <label title="How long each image is exposed, in seconds">Exposure of each image <input type="number" min="0" step="any" value={exposure} aria-label="Exposure of each image (s)" onChange={e => set({ exposure: e.target.value })} /> s</label>
      {kind === 'temperature' && <>
        <label title="Every chosen sample is measured at one temperature before the heater goes on to the next.">Temperatures (°C) <input aria-label="Temperatures (°C)" value={temps} onChange={e => set({ temps: e.target.value })} /></label>
        <label title="The heater goes to the temperature, waits until it is within 1 °C, then waits this long before the first image.">Wait at each temperature <input type="number" min="0" step="any" aria-label="Wait at each temperature (s)" value={soak} onChange={e => set({ soak: e.target.value })} /> s</label>
        <small>The first sample at each temperature starts the heating; the others follow at once. The heater stays at the last temperature.</small></>}
      {kind === 'arc' && <label>WAXS angles (°) <input aria-label="Arc angles (°)" value={arc} onChange={e => set({ arc: e.target.value })} /></label>}
      {kind === 'energy' && <>
        <label title="The energy where the element absorbs strongly. The scan runs from a little below to a little above it">Edge <select aria-label="Absorption edge" value={edge} onChange={e => set({ edge: e.target.value, ...(EDGES[e.target.value] ? { regions: regionsAt(EDGES[e.target.value], count) } : {}) })}>
          {Object.keys(EDGES).map(k => <option key={k} value={k}>{edgeName(k)}</option>)}</select></label>
        <label title="Fewer energies are faster, more show finer features. Steps stay finest at the edge.">Energies <input type="range" min="20" max="300" step="10" aria-label="Number of energies" value={count}
          onChange={e => set({ count: +e.target.value, regions: regionsAt(EDGES[edge], +e.target.value) })} /> {draft.energy.steps.every(s => s > 0) ? energyCount(regions) : '—'}</label>
        <Regions value={regions} change={next => set({ regions: next })} />
        <label className="choice"><input type="checkbox" checked={back} onChange={e => set({ back: e.target.checked })} /> Go back to the present energy at the end</label>
        <label>Direction <select aria-label="Direction of the energy scans" value={order} disabled={repeat} onChange={e => set({ order: e.target.value })}>
          <option value="alternate">up, then down for the next sample (faster)</option><option value="same">always up</option></select></label>
        <label className="choice" title="If the two scans of a sample differ, the beam changed it, or the energy did not come back to the same value."><input type="checkbox" checked={repeat} onChange={e => set({ repeat: e.target.checked })} /> Repeat each scan backwards, to check for beam damage</label>
        <label className="choice" title={fresh ? 'The spots are spread evenly over an area around the sample position.' : ''}><input type="checkbox" checked={spots} disabled={!fresh && !spots} onChange={e => set({ spots: e.target.checked })} /> A new spot for each energy</label>
        {!fresh && <small>New spots need an update of the beamline software. Ask staff.</small>}
        {spots && <div className="sizes"><label>within <input type="number" min="0" step="any" aria-label="Width of the spots (µm)" value={spotsX} onChange={e => set({ spotsX: e.target.value })} /> µm in X</label>
          <label>and <input type="number" min="0" step="any" aria-label="Height of the spots (µm)" value={spotsY} onChange={e => set({ spotsY: e.target.value })} /> µm in Y</label></div>}
      </>}
      <span className="shutter-choice" title="The shutter that lets the X-ray beam through to the sample">Photon shutter:
        <label className="choice"><input type="checkbox" checked={open} onChange={e => set({ open: e.target.checked })} /> open first</label>
        <label className="choice"><input type="checkbox" checked={close} onChange={e => set({ close: e.target.checked })} /> close at the end</label></span>
      {q === 'both' && <small>Below about 15° the WAXS detector shadows part of the SAXS image.</small>}
    </fieldset>
    <div className="actions">
      {!current && <button className="primary" disabled={busy || Boolean(problem)} onClick={() => send(false)}>Check the plan</button>}
      {problem && <small role="status">{problem}</small>}
    </div>
    {current && !problem && <div className="measure-plan" role="status">
      <strong>{current.runs} {current.runs === 1 ? 'scan' : 'scans'}, {current.images} {current.images === 1 ? 'image' : 'images'}</strong>
      {' '}· at least {duration(current.seconds)}, plus moves and readout
      {current.warnings.map(w => <p key={w} role="alert">{w}</p>)}
      {current.notes?.length > 0 && <small>{current.notes.join(' ')}</small>}
      <div className="actions">
        {canStart && <button className="primary" disabled={busy} onClick={() => send(true, true)}>Add and start now</button>}
        <button className={canStart ? '' : 'primary'} disabled={busy} onClick={() => send(true)}>Add {current.runs === 1 ? 'this scan' : `these ${current.runs} scans`} to the queue</button></div>
      <ol>{current.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
    </div>}
    <output role="status">{notice}</output>
  </section>;
}
