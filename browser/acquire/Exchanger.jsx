import React, { useState } from 'react';
import { request, usePoll } from './app';
import { hasPosition } from './sampleData';
import { when } from './setupLogic';
import BarPlaces from './BarPlaces';

const MOVING = ['loading', 'returning', 'held'];
const SEEN = { full: 'Full', empty: 'Empty', unknown: 'Not known' };

function count(samples, holder, bookmarks) {
  const mine = samples.filter((s) => s.holder_id === holder.id);
  return { all: mine.length, placed: mine.filter(hasPosition).length, aligned: mine.filter((s) => s.aligned?.ok).length, measured: mine.filter((s) => bookmarks.fates?.[s.id]?.word === 'measured').length };
}

function Place({ cell, holder, bars, bookmarks, view, caps, act, busy, staff }) {
  const on = cell.on_stage, bar = holder, c = bar && count(bookmarks.samples || [], bar, bookmarks);
  const free = bars.filter((b) => !b.place || b.place === cell.place);
  const own = bar ? { place: cell.place, id: bar.id } : null;
  async function choose(id) {
    const other = bars.find((b) => b.place === cell.place && b.id !== id);
    if (other) await bookmarks.edit({ op: 'bar_place', holder_id: other.id, place: null });
    if (id) {
      const mover = bars.find((b) => b.id === id);
      if (mover?.place) await bookmarks.edit({ op: 'bar_place', holder_id: id, place: null });
      await bookmarks.edit({ op: 'bar_place', holder_id: id, place: cell.place });
    }
  }
  const missing = !caps?.plans?.includes('exchange_holder');
  const reason = !bar ? '' : bar.id === view.mounted && on ? 'This bar is on the stage.' : missing ? 'The worker does not offer exchange_holder yet.' : view.why_not_load;
  const odd = view.mismatches.find((m) => m.startsWith(`Place ${cell.place} `));
  return <div className={`exchange-place ${cell.seen} ${on ? 'on-stage' : ''} ${odd ? 'odd' : ''}`}>
    <div className="place-head"><b>Place {cell.place}</b><span className="seen">{on ? "On the stage" : SEEN[cell.seen]}</span></div>
    {bar ? <>
      <strong>{bar.name}</strong>
      <small>{c.all} samples · {c.placed} placed · {c.aligned} aligned · {c.measured} measured</small>
    </> : <em>{cell.seen === 'full' ? 'Something is here, but no bar is kept in this place.' : 'No bar is kept in this place.'}</em>}
    <div className="place-row">
      <select aria-label={`Bar kept in place ${cell.place}`} title="Which bar is kept in this place" value={bar?.id || ''} onChange={(e) => act(`place${cell.place}`, () => choose(e.target.value))}>
        <option value="">No bar kept here</option>{free.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select>
      {bar && <button className="primary" disabled={Boolean(reason) || busy}
        onClick={() => window.confirm(`Load ${bar.name}?\n${view.mounted && view.slot ? `The bar on the stage goes back to its own place first. ` : ''}It takes about 3 minutes. Nothing else can move the stages meanwhile.`) && act(`load${cell.place}`, () => request('exchanger', undefined, 'POST', { action: 'load', holder_id: bar.id }))}>Load</button>}
    </div>
    {reason && bar && reason !== view.why_not_load && <small className="why">{reason}</small>}
    {odd && <small className="why bad">{odd}</small>}
  </div>;
}

export default function Exchanger({ state, staff, bookmarks }) {
  const [view, error] = usePoll('exchanger-state', 1500), [notes, setNotes] = useState({}), [busy, setBusy] = useState(false);
  const caps = state?.capabilities;
  async function act(key, work) {
    setBusy(true);
    setNotes((n) => ({ ...n, [key]: '' }));
    try {
      await work();
    } catch (err) {
      setNotes((n) => ({ ...n, [key]: err.message }));
    } finally {
      setBusy(false);
    }
  }
  const send = (action, extra = {}) => request('exchanger', undefined, 'POST', { action, ...extra });
  if (error && !view) return <p role="alert">{error}</p>;
  if (!view) return <p>Looking at the sample exchanger…</p>;
  if (!view.configured) return <section className="exchanger"><p role="status">The sample exchanger is not set up here: its readings are not in the address table yet. Ask a controls person to add them. Until then bars are changed by hand, and the page Samples says which one is on the stage.</p></section>;
  const bars = bookmarks.holders || [], byPlace = Object.fromEntries(bars.filter((b) => b.place).map((b) => [b.place, b]));
  const moving = MOVING.includes(view.state), stopped = ['aborted', 'fault'].includes(view.state), exchange = view.exchange;
  const onStage = moving || stopped ? (view.slot ? byPlace[view.slot] : null) : bars.find((b) => b.id === view.mounted);
  const rows = [0, 1, 2, 3], here = (r, c) => view.places.find((p) => p.row === r && p.column === c);
  const reasonLoad = view.why_not_load, noReturn = view.why_not_return;
  return <section className="exchanger" aria-label="Sample exchanger">
    <p className={`exchange-sentence ${view.safe.ok ? 'ok' : 'bad'}`} role="status">{view.safe.text}</p>
    {(moving || stopped) && exchange && <div className="exchange-now">
      <div className="setup-row">
        {view.state === 'held' ? <button onClick={() => act('hold', () => send('resume'))}>Resume</button> : view.state !== 'aborted' && !stopped && <button onClick={() => act('hold', () => send('hold'))}>Hold</button>}
        {!stopped && <button className="risky" onClick={() => window.confirm('Stop the sample exchanger? Nothing moves until staff have looked at it. The bar may be left in the gripper.') && act('hold', () => send('abort'))}>Stop</button>}
        {stopped && staff && <button className="primary" onClick={() => window.confirm('Bring the arm home? Look first that nothing is in its way.') && act('hold', () => send('recover'))}>Recover: bring the arm home</button>}
        {stopped && !staff && <small className="why">Recovering needs staff tools.</small>}
        {notes.hold && <small className="why bad" role="alert">{notes.hold}</small>}
      </div></div>}
    {!moving && !stopped && view.result && !view.result.ok && <p className="why bad">The last exchange did not work: {view.result.reason || 'it stopped'}.</p>}
    <div className="exchange-stage">
      <div><b>On the stage</b> {onStage ? <>{onStage.name}{onStage.place ? ` (place ${onStage.place})` : ''}</> : view.slot === 0 ? 'nothing' : 'not known'}
        {view.gripper ? <> · The gripper holds {byPlace[view.gripper]?.name || `the bar of place ${view.gripper}`}</> : view.gripper === null ? <> · Whether the gripper holds a bar is not known</> : null}</div>
      <button disabled={busy || Boolean(noReturn) || !view.slot} onClick={() => window.confirm(`Return ${onStage?.name || 'the bar'} to its place? The stage is empty afterwards.`) && act('return', () => send('return'))}>Return the bar</button>
      {(!view.slot || (noReturn && noReturn !== reasonLoad)) && <small className="why">{!view.slot ? 'No bar is on the stage.' : noReturn}</small>}
      {notes.return && <small className="why bad" role="alert">{notes.return}</small>}
    </div>
    {!moving && !stopped && <div className="exchange-confirm">
      {view.stage_confirmed ? <small>Confirmed by {view.stage.by}, {when(view.stage.at)}: no special stage is on the sample stage and the nanopositioner is in place. This is asked again after the chamber was vented.
        {' '}<button className="quiet-link" onClick={() => act('stage', () => send('stage_ok', { confirmed: true }))}>Confirm again</button></small>
        : <><span>Before a bar is changed: is the nanopositioner (the SmarAct stage) on the sample stage, and no special stage (for example a heating stage) installed?</span>
          <button className="primary" disabled={busy} onClick={() => act('stage', () => send('stage_ok', { confirmed: true }))}>Yes, that is so</button></>}
      {notes.stage && <small className="why bad" role="alert">{notes.stage}</small>}
    </div>}
    {view.homing?.pending && <p className="why bad" role="status">The stage motors (SmarActs) were not homed after a bar was loaded by hand ({view.homing.by}, {when(view.homing.since || view.homing.at)}). Saved positions and alignments may be off. Loading by the exchanger homes them.</p>}
    {reasonLoad && <p className="exchange-why" role="status">Loading is not possible now: {reasonLoad}</p>}
    {Object.entries(notes).filter(([k, v]) => v && k.startsWith('load')).map(([k, v]) => <p key={k} className="why bad" role="alert">{v}</p>)}
    <div className="exchange-garage" aria-label="The garage">
      {rows.flatMap((r) => [0, 1].map((c) => { const cell = here(r, c); return <Place key={cell.place} {...{ cell, bars, bookmarks, view, caps, act, busy, staff }} holder={byPlace[cell.place]} />; }))}
    </div>
    {Object.entries(notes).filter(([k, v]) => v && k.startsWith('place')).map(([k, v]) => <p key={k} className="why bad" role="alert">{v}</p>)}
    {view.mismatches.length > 0 && <ul className="exchange-odd">{view.mismatches.map((m) => <li key={m}>{m}</li>)}</ul>}
    <BarPlaces bookmarks={bookmarks} view={view} />
    {bars.some((b) => !b.place) && <small>Not in a place: {bars.filter((b) => !b.place).map((b) => b.name).join(', ')}. A bar in no place cannot be loaded by the exchanger.</small>}
  </section>;
}
