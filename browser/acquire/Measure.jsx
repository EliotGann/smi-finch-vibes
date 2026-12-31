import React, { useEffect, useState } from 'react';
import { usePassing } from './usePassing';
import { duration } from './QueueBar';
import { usePoll } from './app';
import { FIRST, STARTS, imagesOf, problemOf, startOf, upgraded, wire } from './changes';
import MeasureAdvanced from './MeasureAdvanced';
import MeasureChanges from './MeasureChanges';
import NightPlan from './NightPlan';
import { askOthers, foreign, othersIn, useOurs } from './owner';
import { useCheckFirst, useCheckWait } from './checkFirst';
import { details, fatesOf, hasPosition, poseOf } from './sampleData';

const stored = (key, otherwise) => { try { return JSON.parse(localStorage.getItem(key)) || otherwise; } catch { return otherwise; } };

// The settings stay for the next holder and the next visit; named ones can be kept next to them.
function useSettings() {
  const [settings, setSettings] = useState(() => upgraded(stored('smi.measure', {})));
  const [saved, setSaved] = useState(() => Object.fromEntries(Object.entries(stored('smi.recipes', {})).map(([k, v]) => [k, upgraded(v)])));
  useEffect(() => localStorage.setItem('smi.measure', JSON.stringify(settings)), [settings]);
  useEffect(() => localStorage.setItem('smi.recipes', JSON.stringify(saved)), [saved]);
  return [settings, (change) => setSettings((s) => ({ ...s, ...change })), saved, setSaved];
}

// Columns of the spreadsheet that belong to one sample: its exposure time, the length and points of its line, and the angle at which it faces the beam.
function ownSettings(sample, { on, mapX, mapNx, mapY, mapNy, mapStart }) {
  const columns = Object.entries(details(sample));
  const read = (test) => { const [, v] = columns.find(([k]) => test.test(k)) || []; return v !== '' && v != null && Number.isFinite(+v) ? +v : null; };
  const found = {}, exposure = read(/^exposure\b/i), length = read(/^(scan )?length\b/i), points = read(/^points\b/i), step = read(/^step\b/i), turn = read(/^(phi|rotation|zero angle|zero)\b/i);
  if (exposure > 0) found.exposure = exposure;
  const offset = [read(/^offset x\b/i) || 0, read(/^offset y\b/i) || 0];
  if (offset.some(Boolean)) found.offset = offset;
  if (on.includes('phi') && turn) found.turn = turn;
  if (on.includes('positions') && (length > 0 || points > 1)) {
    const down = +mapNy > 1 && +mapY > 0, size = length > 0 ? length : +(down ? mapY : mapX);  // along the line that is set up; X for a map
    const n = points > 1 ? Math.round(points) : step > 0 ? Math.floor(size / step + 1e-6) + 1 : Math.max(2, Math.round(size / ((down ? mapY : mapX) / ((down ? mapNy : mapNx) - 1))) + 1);
    found.pattern = down && !(+mapNx > 1 && +mapX > 0) ? { height: size, ny: n, start: mapStart } : down ? null : { width: size, nx: n, start: mapStart };
    if (!found.pattern) delete found.pattern;
  }
  return found;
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

// Most steps are alike, so the first few and the last say it; the rest is one click away.
function Steps({ steps }) {
  const [all, setAll] = useState(false), long = steps.length > 9;
  return <>
    <ol>{steps.map((s, i) => (all || !long || i < 5 || i > steps.length - 3) && <li key={i} value={i + 1}>{s}</li>)}</ol>
    {long && <button className="quiet-link" onClick={() => setAll(!all)}>{all ? 'Show fewer steps' : `Show all ${steps.length} steps`}</button>}
  </>;
}

// Everyday measurements of listed samples. The server builds and checks the queue items.
export default function Measure({ state, bookmarks, request }) {
  const { samples = [], marked, setMarked, mounted, holders = [] } = bookmarks;
  const [settings, set, saved, setSaved] = useSettings();
  const { q, exposure, on, open, close } = settings;
  const [here, setHere] = useState(false), [name, setName] = useState('');
  const [status] = usePoll('beamline-status', 5000), stages = ['linkam', 'lakeshore'].filter((k) => Number.isFinite(status?.[k]?.temperature)), heater = stages.length > 0;
  const [plan, setPlan] = useState(null), [notice, setNotice] = usePassing(), [busy, setBusy] = useState(false);
  const [wish, setWish] = useState({ order: [], important: 0 }), [checkFirst, setCheckFirst, byHand] = useCheckFirst(), [waitMin, setWaitMin] = useCheckWait();
  const ours = useOurs(), mineOnly = ours.only && Boolean(ours.name);
  const everyChosen = marked.map(m => samples.find(s => s.id === m.id)).filter(Boolean);
  const chosen = mineOnly ? everyChosen.filter(s => !foreign(s, ours.name)) : everyChosen, hidden = everyChosen.length - chosen.length;
  const onHolder = samples.filter(s => s.holder_id === mounted && hasPosition(s) && !s.md?.gone && !(mineOnly && foreign(s, ours.name)));
  const listed = samples.filter(s => s.holder_id === mounted).length, unplaced = mounted ? listed - onHolder.length : 0;
  // What the last hundred queue steps measured of these samples, to carry on where an earlier batch stopped.
  const fates = fatesOf(state), done = chosen.filter(s => ['measured', 'waiting', 'running'].includes(fates[s.id]?.word));
  // Samples with a position on the bars that were chosen, that are not chosen and not measured yet: easily forgotten, such as one that was renamed.
  const chosenBars = new Set(chosen.map(s => s.holder_id).filter(Boolean));
  const forgotten = here ? [] : samples.filter(s => chosenBars.has(s.holder_id) && hasPosition(s) && !s.md?.gone && !chosen.some(c => c.id === s.id) && !['measured', 'waiting', 'running'].includes(fates[s.id]?.word));
  // Values of the spreadsheet that some of the chosen samples share, to leave those out in one go.
  const groups = here || chosen.length < 3 ? [] : [...new Set(chosen.flatMap(s => Object.keys(s.md?.columns || {})))].flatMap(column => {
    const values = [...new Set(chosen.map(s => String(s.md?.columns?.[column] ?? '')))].filter(Boolean);
    return values.length < 2 || values.length > 8 ? [] : values.map(value => ({ column, value, ids: chosen.filter(s => String(s.md?.columns?.[column] ?? '') === value).map(s => s.id) }));
  });
  const own = new Map(chosen.map(s => [s.id, ownSettings(s, settings)])), special = chosen.filter(s => Object.keys(own.get(s.id)).length);
  const words = [...new Set(special.flatMap(s => Object.keys(own.get(s.id))))].map(k => ({ exposure: 'exposure time', pattern: 'line', turn: 'zero angle', offset: 'offset' })[k]);
  const draft = {
    samples: here ? [] : chosen.map(s => ({ id: s.id, holder_id: s.holder_id, updated: s.updated, name: s.name, project: s.md?.project_name || '', owner: s.md?.owner || '', metadata: details(s), ...own.get(s.id),
      ...(hasPosition(s) ? { at: [poseOf(s).piezo_x, poseOf(s).piezo_y] } : {}) })),
    here: here ? name : '', q, exposure: Number(exposure), open_shutter: open, close_shutter: close, ...wire(settings),
    ...(here ? {} : { important: wish.important > 0 ? chosen.slice(0, wish.important).map(s => s.id) : [], bars_order: wish.order, check_first: checkFirst, check_timeout: checkFirst && state?.capabilities?.wait_timeout ? Math.round(waitMin * 60) : 0 }) };
  const fresh = state?.capabilities?.fresh_spots, counts = imagesOf(settings);
  const plans = state?.capabilities?.plans || [];
  const caps = { align: state?.capabilities?.aligns, together: plans.includes('align_samples'), wait: plans.includes('wait_for_go'), exposures: state?.capabilities?.exposures, stages };
  const stage = holders.find(h => h.id === mounted)?.name;
  const strays = !here && chosen.some(s => s.holder_id !== mounted), loose = !here && chosen.some(s => !s.holder_id);
  // Other bars with samples that have positions: they can be planned now and are measured one bar after the other.
  const others = holders.filter(h => h.id !== mounted).map(h => ({ ...h, placed: samples.filter(s => s.holder_id === h.id && hasPosition(s) && !s.md?.gone && !(mineOnly && foreign(s, ours.name))) })).filter(h => h.placed.length);
  const bars = new Set(chosen.map(s => s.holder_id)).size, exchanger = state?.capabilities?.plans?.includes('exchange_holder');
  const key = JSON.stringify(draft), current = plan?.key === key ? plan : null;
  const problem = !state?.connected ? 'Waiting for the queue connection.'
    : here ? (!name.trim() ? 'Enter a name for this measurement.' : on.includes('incidence') || settings.beside || +settings.moveX || +settings.moveY ? 'Incidence angles, backgrounds and shifts need samples from the list.' : problemOf(settings))
      : !chosen.length ? 'Choose samples first, or measure where the stage is now.'
        : loose ? 'Some of these samples are on no bar or holder.'
          : on.includes('temperature') && status && !stages.includes(settings.heater) ? `The heating stage ${settings.heater === 'linkam' ? 'Linkam' : 'Lakeshore'} is not connected, or not in use (Environment page).`
          : chosen.some(s => s.md?.gone) ? `${chosen.filter(s => s.md?.gone).map(s => s.name).slice(0, 3).join(', ')} fell off its bar. Leave it out.`
          : chosen.some(s => !hasPosition(s)) ? 'Some checked samples have no position yet. Place them on the Camera page.'
            : on.includes('incidence') && settings.align !== 'no' && !caps.align ? 'Aligning in the queue needs an update of the beamline software. Choose “no, use the saved angles”, or ask staff.' : problemOf(settings);
  // Nothing else waits, so what starts is the plan on this page.
  const canStart = state?.idle && !state.count && !state.running_uid && open && state.queue_enabled;
  async function send(submit, start) {
    if (submit && !askOthers(chosen, `Add ${chosen.length} scans to the queue?`)) return;
    if (submit && current?.ask?.length && !window.confirm(`${current.ask.join('.\n\n')}.\n\nMeasure anyway?`)) return;
    setBusy(true);
    setNotice(submit ? 'Adding…' : 'Checking…');
    try {
      const reply = await (await request('measure', undefined, 'POST', { draft, submit, start })).json();
      setPlan(submit ? null : { ...reply, key });
      setNotice(submit ? reply.message : '');
      return true;
    } catch (err) {
      setPlan(null);
      setNotice(submit ? `${err.message} Check the queue before trying again.` : err.message);
    } finally {
      setBusy(false);
    }
  }
  const owners = chosen.reduce((found, s) => (s.md?.owner ? { ...found, [s.md.owner]: (found[s.md.owner] || 0) + 1 } : found), {});
  const wishKey = JSON.stringify([wish.order, wish.important]);
  useEffect(() => { if (plan && !problem) send(false); }, [wishKey]); // eslint-disable-line react-hooks/exhaustive-deps
  return <div className="measure-room"><section className="measure" aria-label="Measure samples">
    <fieldset disabled={busy}>
      <legend>Samples</legend>
      <label className="choice"><input type="radio" checked={!here} onChange={() => setHere(false)} /> {!chosen.length ? 'Samples from the list' : chosen.length === 1 ? '1 sample from the list' : `${chosen.length} samples from the list`}</label>
      <label className="choice"><input type="radio" checked={here} onChange={() => setHere(true)} /> Only where the stage is now (nothing moves)</label>
      {!here && <>
        <button type="button" className={strays || !chosen.length ? 'primary' : ''} disabled={!onHolder.length || (chosen.length === onHolder.length && !strays)} onClick={() => setMarked(onHolder)}>
          {strays ? 'Use instead' : 'Choose'} all {onHolder.length} placed on {stage || 'the bar or holder on the stage'}</button>
        {others.map(h => { const have = h.placed.every(s => marked.some(m => m.id === s.id)); return <button type="button" key={h.id} disabled={have}
          title={exchanger ? 'The sample exchanger brings it' : 'The queue stops when the bar has to be changed'} onClick={() => askOthers(h.placed, `Also all ${h.placed.length} on ${h.name}?`) && setMarked([...marked, ...h.placed.filter(s => !marked.some(m => m.id === s.id))])}>Also all {h.placed.length} on {h.name}{h.owner ? ` (${h.owner})` : ''}</button>; })}
        {!here && groups.length > 0 && <select aria-label="Leave out samples by a column" value="" onChange={e => { const g = groups[+e.target.value]; setMarked(marked.filter(m => !g.ids.includes(m.id))); }}>
          <option value="">Leave out those with…</option>{groups.map((g, i) => <option key={i} value={i}>{g.column} {g.value} ({g.ids.length})</option>)}</select>}
        {!here && done.length > 0 && done.length < chosen.length && <button type="button" title="To carry on where an earlier batch stopped" onClick={() => setMarked(marked.filter(m => !done.some(d => d.id === m.id)))}>Leave out the {done.length} measured or waiting already</button>}
        {strays && !loose && <small role="status">{bars > 1 ? `Samples on ${bars} bars. ` : 'These are not on the bar that is on the stage. '}{exchanger ? 'The sample exchanger changes them.' : 'The queue stops when the bar has to be changed, and waits for you.'}</small>}
        {!onHolder.length && <small>{!stage ? 'First say which bar or holder is on the stage: open Samples, then the bar or holder.' : `No sample on ${stage} has a position yet. Place them on the Camera page.`}</small>}
        {unplaced > 0 && <small role="status" className="stray"><b>{unplaced} of {listed} samples on {stage} have no position</b> and cannot be measured yet. Place them on the Camera page, or import positions.</small>}
        {hidden > 0 && <small role="status">{hidden} chosen samples of others are left out, because Only ours is on ({othersIn(everyChosen)}).</small>}
        {forgotten.length > 0 && <small role="status" className="stray"><b>{forgotten.length} more on {chosenBars.size === 1 ? 'this bar' : 'these bars'} {forgotten.length === 1 ? 'is' : 'are'} not chosen</b>: {forgotten.slice(0, 3).map(s => s.name).join(', ')}{forgotten.length > 3 ? ' …' : ''}.
          <button type="button" onClick={() => setMarked([...marked, ...forgotten])}>Choose {forgotten.length === 1 ? 'it' : 'them'} too</button></small>}
        {chosen.some(s => s.md?.to_confirm) && <small role="status">◐ {chosen.filter(s => s.md?.to_confirm).length} positions were worked out and not yet confirmed. Look at them on the camera first, or the scan may miss the film.</small>}
        {chosen.length > 0 && <ol className="measure-samples">{chosen.map((s, i) => <li key={s.id} className={s.holder_id === mounted ? '' : 'stray'}><button type="button" aria-label={`${s.name} earlier`} title="Measure it earlier" disabled={!i} onClick={() => { const next = [...marked], a = next.findIndex(m => m.id === s.id), b = next.findIndex(m => m.id === chosen[i - 1].id); [next[a], next[b]] = [next[b], next[a]]; setMarked(next); }}>↑</button> {s.name}{s.holder_id !== mounted && ` (on ${s.holder || 'no holder'})`}{fates[s.id] && <small className="fate">{fates[s.id].word}</small>}
          <button type="button" aria-label={`Leave out ${s.name}`} onClick={() => setMarked(marked.filter(m => m.id !== s.id))}>×</button></li>)}</ol>}
      </>}
      {here && <label>Sample name <input aria-label="Name of this measurement" value={name} maxLength={128} onChange={e => setName(e.target.value)} /></label>}
    </fieldset>
    <fieldset disabled={busy}>
      <legend>Measurement</legend>
      <Recipes {...{ settings, set, saved, setSaved }} />
      <label title="Ticks what usually changes in such an experiment. Tick more below">Start from <select aria-label="At each sample" value={startOf(on)} onChange={e => set({ on: STARTS[e.target.value][1], ...(e.target.value !== 'image' && q === 'saxs' && STARTS[e.target.value][1].includes('arc') ? { q: 'both' } : {}) })}>
        {!startOf(on) && <option value="">A combination, as ticked below</option>}
        {Object.entries(STARTS).map(([k, [text]]) => <option key={k} value={k} disabled={(k === 'temperature' && !heater) || (k === 'incidence' && here)}
          title={k === 'temperature' && !heater ? 'No heating stage is connected.' : undefined}>{text}{k === 'temperature' && !heater ? ' (heating stage not connected)' : ''}</option>)}</select></label>
      <label title="SAXS looks at small angles with the far detector, WAXS at wide angles with the near one">Detectors <select aria-label="Detectors" value={q} onChange={e => set({ q: e.target.value })}>
        <option value="both">SAXS and WAXS</option><option value="saxs">SAXS (pil2M, small angles)</option><option value="waxs">WAXS (pil900KW, wide angles)</option></select></label>
      <label title="How long each image is exposed, in seconds">Exposure of each image <input type="number" min="0" step="any" value={exposure} aria-label="Exposure of each image (s)" onChange={e => set({ exposure: e.target.value })} /> s</label>
      {!here && special.length > 0 && <small role="status">{special.length === chosen.length ? 'All samples have' : `${special.length} of ${chosen.length} samples have`} their own {words.join(' and ')} from the spreadsheet, and that is used.</small>}
      <MeasureChanges s={settings} set={set} {...{ caps, heater, here, fresh }} />
      {counts?.length > 1 && <small role="status">{counts.join(' × ')} = <b>{counts.reduce((a, b) => a * b)} images</b> of each sample</small>}
      <details className="more"><summary>Pictures, background, offset, condition, names{(settings.pictures || settings.beside || settings.condition || settings.suffix || +settings.moveX || +settings.moveY) ? ' (in use)' : ''}</summary>
        <label className="choice"><input type="checkbox" checked={settings.pictures} disabled={here} onChange={e => set({ pictures: e.target.checked })} /> A camera picture of each sample</label>
        <label className="choice" title="The same measurement again on an empty place next to each sample. Its name ends in _bkg"><input type="checkbox" checked={settings.beside} disabled={here} onChange={e => set({ beside: e.target.checked })} /> Also a background beside each sample</label>
        {settings.beside && <div className="sizes"><label><input type="number" step="any" aria-label="Background beside in X (µm)" value={settings.besideX} onChange={e => set({ besideX: e.target.value })} /> µm in X</label>
          <label>and <input type="number" step="any" aria-label="Background beside in Y (µm)" value={settings.besideY} onChange={e => set({ besideY: e.target.value })} /> µm in Y</label></div>}
        {!here && <div className="sizes"><label title="For a fresh place on samples you measured before, or when all positions are off by the same">Measure beside the saved positions by <input type="number" step="any" aria-label="Beside in X (µm)" value={settings.moveX} onChange={e => set({ moveX: e.target.value })} /> µm in X</label>
          <label>and <input type="number" step="any" aria-label="Beside in Y (µm)" value={settings.moveY} onChange={e => set({ moveY: e.target.value })} /> µm in Y</label></div>}
        <label title="What you plan for the scans you add now. It is written into those scans, so that you can search for it later. What is true right now, also for scans already waiting, goes in Note at the top">Condition <input aria-label="Condition" maxLength={200} placeholder="-0.5 V, 80 % humidity" value={settings.condition} onChange={e => set({ condition: e.target.value })} /></label>
        <label title="Such as _run2, to tell a repeat from the first time">Add to every name <input aria-label="Add to every name" maxLength={60} placeholder="_run2" value={settings.suffix} onChange={e => set({ suffix: e.target.value })} /></label>
      </details>
      <MeasureAdvanced s={settings} set={set} caps={caps} sample={here ? name || 'sample' : chosen[0]?.name || 'sample'} />
      <span className="shutter-choice" title="The shutter that lets the X-ray beam through to the sample">Photon shutter:
        <label className="choice"><input type="checkbox" checked={open} onChange={e => set({ open: e.target.checked })} /> open first</label>
        <label className="choice"><input type="checkbox" checked={close} onChange={e => set({ close: e.target.checked })} /> close at the end</label></span>
      {!here && <label className="choice" title="The queue goes to the first sample of each bar and stops, so that you see on the camera that the right bar is there. Press Start to go on"><input type="checkbox" checked={checkFirst} onChange={e => setCheckFirst(e.target.checked)} /> Stop at the first sample of each bar, to look at it on the camera{byHand && checkFirst ? ' (bars put in by hand)' : ''}</label>}
      {!here && checkFirst && <span className="check-wait"><small>{state?.capabilities?.plans?.includes('wait_for_go') ? 'The queue waits there for Go, and you press it on any page.' : 'The queue stops there, and you press Start.'}{chosen.length ? ` It waits once for each bar: ${new Set(chosen.map(s => s.holder_id)).size} times.` : ''}</small>
        <label className="choice" title={state?.capabilities?.wait_timeout ? 'If nobody answers, the queue goes on by itself, as if you had looked and all was right' : 'The worker\'s wait for Go has no time limit yet, so the night could stand still until somebody comes'}>
          <input type="checkbox" disabled={!state?.capabilities?.wait_timeout} checked={Boolean(state?.capabilities?.wait_timeout) && waitMin > 0} onChange={e => setWaitMin(e.target.checked ? 10 : 0)} /> Go on by itself after
          <input type="number" min="1" max="600" aria-label="Minutes until it goes on by itself" disabled={!state?.capabilities?.wait_timeout || !waitMin} value={waitMin || 10} onChange={e => setWaitMin(Math.max(1, +e.target.value || 10))} /> min if nobody answers
          {!state?.capabilities?.wait_timeout && <small className="why"> (the worker cannot yet: see CONTRACT.md)</small>}</label></span>}
      {q === 'both' && <small>Below about 15° the WAXS detector shadows part of the SAXS image.</small>}
    </fieldset>
    <div className="outcome">
    <div className="actions">
      {!current && <button className="primary" disabled={busy || Boolean(problem)} onClick={() => send(false)}>Check the plan</button>}
      {problem && <small role="status">{problem}</small>}
    </div>
    {current && !problem && <div className="measure-plan" role="status">
      <strong className={current.seconds > 7200 || current.images > 2000 ? 'large' : ''}>{current.runs} {current.runs === 1 ? 'scan' : 'scans'}, {current.images} {current.images === 1 ? 'image' : 'images'}, at least {duration(current.seconds)}</strong> plus moves and readout
      {Object.keys(owners).length > 0 && <p className="whose-plan">Whose: {Object.entries(owners).map(([o, n]) => `${o} ${n}`).join(', ')}.</p>}
      <NightPlan plan={current} waiting={state?.scan_seconds || 0} names={Object.fromEntries(holders.map(h => [h.id, h.name]))} wish={wish} setWish={setWish} important={chosen.length} />
      {current.warnings.map(w => <p key={w} role="alert">{w}</p>)}
      <div className="actions">
        {canStart && <button className="primary" disabled={busy} onClick={async () => { if (await send(true)) window.dispatchEvent(new Event('smi:start')); }}>Add and start now ({duration(current.seconds)})</button>}
        <button className={canStart ? '' : 'primary'} disabled={busy} onClick={() => send(true)}>Add {current.runs === 1 ? 'this scan' : `these ${current.runs} scans`} to the queue</button></div>
      <Steps steps={current.steps} />
      {current.notes?.length > 0 && <ul className="notes">{current.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
    </div>}
    <output role="status">{notice}</output>
    </div>
  </section></div>;
}
