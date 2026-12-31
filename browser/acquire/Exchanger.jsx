import React, { useEffect, useState } from 'react';
import { request, usePoll } from './app';
import { hasPosition } from './sampleData';
import { when } from './setupLogic';
import BarPlaces from './BarPlaces';
import { GripperCheck, useExchangerCommand } from './ExchangeBanner';
import { BarCheck } from './Homing';

const MOVING = ['loading', 'returning', 'held'];
const SHUT = 'The photon shutter is open. It is closed first, then the bar is loaded.';
const SEEN = { full: 'Full', empty: 'Empty', unknown: 'Not known' };

function count(samples, holder, bookmarks) {
  const mine = samples.filter((s) => s.holder_id === holder.id);
  return { all: mine.length, placed: mine.filter(hasPosition).length, aligned: mine.filter((s) => s.aligned?.ok).length, measured: mine.filter((s) => bookmarks.fates?.[s.id]?.word === 'measured').length };
}

function Place({ cell, holder, bars, bookmarks, view, caps, act, busy, staff }) {
  const on = cell.on_stage, bar = holder, c = bar && count(bookmarks.samples || [], bar, bookmarks);
  const free = bars.filter((b) => !b.place || b.place === cell.place);
  async function choose(id) {
    const other = bars.find((b) => b.place === cell.place && b.id !== id);
    if (other) await bookmarks.edit({ op: 'bar_place', holder_id: other.id, place: null });
    if (id) {
      const mover = bars.find((b) => b.id === id);
      if (mover?.place) await bookmarks.edit({ op: 'bar_place', holder_id: id, place: null });
      await bookmarks.edit({ op: 'bar_place', holder_id: id, place: cell.place });
    }
  }
  const missing = !caps?.plans?.includes('exchange_holder'), empty = cell.seen === 'empty' && !on && view.gripper !== cell.place && !MOVING.includes(view.state);
  const reason = !bar ? '' : bar.id === view.mounted && on ? 'This bar is on the stage.' : missing ? 'The worker does not offer exchange_holder yet.'
    : empty ? 'The exchanger says this place is empty: there is nothing to pick up.' : view.why_not_load;
  const shut = view.shutter_only && !empty && bar && !on;
  const odd = view.mismatches.find((m) => m.startsWith(`Place ${cell.place} `));
  const ask = `Load ${bar?.name}?\n${view.mounted && view.slot ? 'The bar on the stage goes back to its own place first. ' : ''}${shut ? `${SHUT}\n` : ''}${cell.seen === 'unknown' ? 'The exchanger does not know whether this place holds a bar.\n' : ''}It takes about 3 minutes. Nothing else can move the stages meanwhile.`;
  return <div className={`exchange-place ${cell.seen} ${on ? 'on-stage' : ''} ${odd ? 'odd' : ''}`}>
    <div className="place-head"><b>Place {cell.place}</b><span className="seen">{on ? 'On the stage' : SEEN[cell.seen]}</span></div>
    {bar ? <>
      <strong>{bar.name}</strong>
      <small>{c.all} samples · {c.placed} placed · {c.aligned} aligned · {c.measured} measured</small>
    </> : <em>{cell.seen === 'full' ? 'Something is here, but no bar is kept in this place.' : 'No bar is kept in this place.'}</em>}
    <div className="place-row">
      <select aria-label={`Bar kept in place ${cell.place}`} title="Which bar is kept in this place" value={bar?.id || ''} onChange={(e) => act(`place${cell.place}`, () => choose(e.target.value))}>
        <option value="">No bar kept here</option>{free.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select>
      {bar && <button className="primary" disabled={Boolean(reason && !shut) || busy}
        onClick={() => window.confirm(ask) && act(`load${cell.place}`, () => request('exchanger', undefined, 'POST', { action: 'load', holder_id: bar.id, ...(shut ? { close_shutter: true } : {}) }))}>{shut ? 'Close the shutter and load' : 'Load'}</button>}
    </div>
    {reason && bar && reason !== view.why_not_load && !(empty && odd) && <small className="why">{reason}</small>}
    {bar && view.waiting?.[bar.id] && <button className="quiet-link" disabled={busy} title="Removes all its steps from the queue at once"
      onClick={() => window.confirm(`Leave ${bar.name} out tonight?\nAll ${view.waiting[bar.id].steps} of its waiting steps leave the queue.`) && act(`leave${cell.place}`, () => request('exchanger', undefined, 'POST', { action: 'leave_out', holder_id: bar.id }))}>Leave {bar.name} out tonight ({view.waiting[bar.id].steps} steps)</button>}
    {odd && <small className="why bad">{odd}{staff ? '' : '. Only staff can correct a place.'}</small>}
  </div>;
}

export default function Exchanger({ state, staff, bookmarks }) {
  const [view, error] = usePoll('exchanger-state', 1500), [notes, setNotes] = useState({}), [busy, setBusy] = useState(false);
  const caps = state?.capabilities;
  useEffect(() => {
    const old = Object.keys(notes).filter((k) => notes[k]);
    if (!old.length) return undefined;
    const timer = setTimeout(() => setNotes({}), 20000); // an old answer goes away by itself
    return () => clearTimeout(timer);
  }, [notes]);
  async function act(key, work) {
    setBusy(true);
    setNotes({});
    try {
      await work();
    } catch (err) {
      setNotes({ [key]: err.message });
    } finally {
      setBusy(false);
    }
  }
  const send = (action, extra = {}) => request('exchanger', undefined, 'POST', { action, ...extra });
  const command = useExchangerCommand();
  if (error && !view) return <p role="alert">{error}</p>;
  if (!view) return <p>Looking at the sample exchanger…</p>;
  if (!view.configured) return <section className="exchanger"><p role="status">The sample exchanger is not set up here: its readings are not in the address table yet. Ask a controls person to add them. Until then bars are changed by hand, and the page Samples says which one is on the stage.</p></section>;
  const bars = bookmarks.holders || [], byPlace = Object.fromEntries(bars.filter((b) => b.place).map((b) => [b.place, b]));
  const moving = MOVING.includes(view.state), stopped = ['aborted', 'fault'].includes(view.state);
  const rows = [0, 1, 2, 3], here = (r, c) => (view.places || []).find((p) => p.row === r && p.column === c);
  const reasonLoad = view.why_not_load, noReturn = view.why_not_return, stage = view.on_stage || {}, level = view.safe?.level || (view.safe?.ok ? 'ok' : 'bad');
  const vented = ['vented', 'venting'].includes(view.chamber);
  const gripper = view.gripper ? `The gripper holds ${byPlace[view.gripper]?.name || `the bar of place ${view.gripper}`}` : view.gripper === null ? 'Whether the gripper holds a bar is not known' : '';
  return <section className="exchanger" aria-label="Sample exchanger">
    <p className={`exchange-sentence ${level}`} role="status">{view.safe?.text}</p>
    {view.problem && <p className="why bad" role="alert">{view.problem}</p>}
    {view.check && <BarCheck check={view.check} command={command} />}
    {!moving && !stopped && view.result && !view.result.ok && view.result.shown && <p className="why bad">The last exchange did not work: {view.result.reason || 'it stopped'}.</p>}
    <div className="exchange-stage">
      <div>{stage.text}{gripper && ` ${gripper}.`}</div>
      <button disabled={busy || Boolean(noReturn) || !view.slot} onClick={() => window.confirm(`Return ${stage.name || 'the bar'} to its place? The stage is empty afterwards.`) && act('return', () => send('return'))}>Return the bar</button>
      {noReturn && noReturn !== reasonLoad && <small className="why">{noReturn}</small>}
      {notes.return && <small className="why bad" role="alert">{notes.return}</small>}
      {stage.told && <small className="why bad" role="status">{stage.told}</small>}
    </div>
    {!moving && !stopped && <div className="exchange-confirm">
      {view.stage_confirmed ? <small>Confirmed by {view.stage?.by}, {when(view.stage?.at)}: no special stage is on the sample stage and the nanopositioner is in place. This is asked again after the chamber was vented.
        {' '}<button className="quiet-link" disabled={vented} onClick={() => act('stage', () => send('stage_ok', { confirmed: true }))}>Confirm again</button></small>
        : <><span>Before a bar is changed: is the nanopositioner (the SmarAct stage) on the sample stage, and no special stage (for example a heating stage) installed?</span>
          <button className="primary" disabled={busy || vented} onClick={() => act('stage', () => send('stage_ok', { confirmed: true }))}>Yes, that is so</button>
          <button disabled={busy || vented} title="Nothing is loaded then. The bar that is on the stage can still be measured" onClick={() => act('stage', () => send('stage_unknown'))}>I do not know</button>
          {view.stage_unknown && <small className="why bad">{view.stage_unknown.by} said at {when(view.stage_unknown.at)} that they do not know. Nothing is loaded until somebody who knows has answered. Ask the beamline staff or your local contact (the Help page says who).{stage.kind === 'bar' ? ` ${stage.name} on the stage can still be measured.` : ''}</small>}
          {vented && <small className="why">Not while the chamber is {view.chamber}: venting voids the answer. Confirm when the stage is as it will be and the chamber is closed and pumping.</small>}</>}
      {notes.stage && <small className="why bad" role="alert">{notes.stage}</small>}
    </div>}
    {view.homing?.pending && <p className="why bad" role="status">The stage motors (SmarActs) were not homed after a bar was loaded by hand ({view.homing.by}, {when(view.homing.since || view.homing.at)}). Saved positions and alignments may be off. Loading by the exchanger homes them.</p>}
    {reasonLoad && <p className="exchange-why" role="status">Loading is not possible now: {reasonLoad}</p>}
    {Object.entries(notes).filter(([k, v]) => v && k.startsWith('load')).map(([k, v]) => <p key={k} className="why bad" role="alert">{v}</p>)}
    {staff && !moving && !stopped && view.gripper === null && <div className="setup-row"><span>The gripper: not known.</span><GripperCheck view={view} bars={view.bars} command={command} />
      {command.problem && <small className="why bad" role="alert">{command.problem}</small>}</div>}
    {view.gripper_check && !moving && !stopped && <small>The gripper was looked at by {view.gripper_check.by}, {when(view.gripper_check.at)}: {view.gripper_check.holds ? `it holds ${byPlace[view.gripper_check.holds]?.name || `the bar of place ${view.gripper_check.holds}`}` : 'it is empty'}.</small>}
    {!moving && <div className="setup-row"><button disabled={busy} title="The sensors of the places are read again, if the exchanger offers that. Nothing moves" onClick={() => act('look', () => send('rescan'))}>Look again at the places</button>
      <small>{view.look?.at ? `The sensors were last read ${when(view.look.at)}.` : 'Nobody has asked the sensors since the exchanger started.'} Nothing moves.</small>
      {notes.look && <small className="why bad" role="alert">{notes.look}</small>}</div>}
    {(view.places || []).length === 8 ? <div className="exchange-garage" aria-label="The garage">
      {rows.flatMap((r) => [0, 1].map((c) => { const cell = here(r, c); return cell ? <Place key={cell.place} {...{ cell, bars, bookmarks, view, caps, act, busy, staff }} holder={byPlace[cell.place]} /> : null; }))}
    </div> : <p className="why bad" role="alert">The places cannot be shown now.</p>}
    {Object.entries(notes).filter(([k, v]) => v && k.startsWith('place')).map(([k, v]) => <p key={k} className="why bad" role="alert">{v}</p>)}
    <BarPlaces bookmarks={bookmarks} view={view} />
    {bars.some((b) => !b.place) && <small>Not in a place: {bars.filter((b) => !b.place).map((b) => b.name).join(', ')}. A bar in no place cannot be loaded by the exchanger.</small>}
  </section>;
}
