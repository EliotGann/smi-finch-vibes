import React, { useState } from 'react';
import { openRun } from '../windows';
import { choices, motorName, show, startRange, unitOf } from './alignTools';

export const FIRST = { device: '', mode: 'rel', detector: '', width: '200', start: '0', stop: '100', points: '21', name: '', first: null, uid: null };

function Outcome({ command }) {
  if (!['scan', 'rel_scan'].includes(command?.plan)) return null;
  const text = command.state === 'finished' ? (command.outcome === 'completed' ? 'Done.' : `Did not work: ${command.message || command.outcome}`)
    : ['accepted', 'sending'].includes(command.state) ? 'Scanning…' : `${command.state} ${command.message || ''}`;
  return <p role="status">{text} {command.run_uids?.map((uid) => <button key={uid} onClick={() => openRun(uid, 'Primary')}>Open in Analysis</button>)}</p>;
}

// A line scan of any motor that may be scanned, around where it is or between two positions. The same routes as a quick scan.
export default function AlignScan({ setup, staff, form, set, now, ready, connected, command, notice, run }) {
  const [busy, setBusy] = useState(false);
  const motor = setup?.motors.find((m) => m.device === form.device), unit = unitOf(motor), reading = setup?.detectors.find((d) => d.key === form.detector);
  const points = +form.points, relative = form.mode === 'rel', huber = motor?.group === 'huber';
  const wrong = !connected ? 'Waiting for the queue connection.' : !motor ? 'Choose a motor.' : !motor.user && !staff ? 'This motor needs staff tools.'
    : !reading ? 'Choose what to read.' : reading.why ? `${reading.name}: ${reading.why.toLowerCase()}.`
      : !(Number.isInteger(points) && points >= 2 && points <= 1000) ? 'Enter 2 to 1000 points.'
        : relative && !(+form.width > 0) ? 'Enter a range above 0.'
          : !relative && (!Number.isFinite(+form.start) || !Number.isFinite(+form.stop) || form.start === '' || form.stop === '' || +form.start === +form.stop) ? 'Enter two different positions.'
            : !relative && huber ? 'The coarse stage is scanned around where it is.' : '';
  const far = !relative ? Math.max(Math.abs(+form.start - now), Math.abs(+form.stop - now)) : 0;
  const body = () => ({ device: form.device, mode: form.mode, detector: form.detector, width: +form.width, start: +form.start, stop: +form.stop, points,
    name: form.name, first: form.first, uid: form.uid });
  async function send(immediately) {
    const ask = !motor.user ? `Scan ${motorName(motor)}? Slits and mirrors change the beam for everybody.`
      : !relative ? `Move ${motorName(motor)} ${Number.isFinite(now) ? `from ${show(now, far)} ` : ''}to ${form.start} ${unit}, then scan to ${form.stop} ${unit}?` : '';
    if (ask && !window.confirm(ask)) return;
    setBusy(true);
    await run({ now: immediately, scan: body() });
    setBusy(false);
  }
  const field = (key, label, more, units = unit) => <label>{label} <input type="number" step="any" value={form[key]} aria-label={`${label}${units ? ` (${units})` : ''}`}
    onChange={(e) => set({ [key]: e.target.value })} {...more} />{units && ` ${units}`}</label>;
  const step = relative ? +form.width / (points - 1) : Math.abs(+form.stop - +form.start) / (points - 1);
  return <section className="align-scan" aria-label="Scan one motor">
    <h3>Scan one motor</h3>
    <label>Motor <select aria-label="Motor to scan" value={form.device} onChange={(e) => set({ device: e.target.value, first: null, uid: null, mode: e.target.value.startsWith('stage_') ? 'rel' : form.mode,
      width: startRange(setup.motors.find((m) => m.device === e.target.value)) })}>
      {choices(setup?.motors, staff).map(([label, list]) => <optgroup key={label} label={label}>{list.map((m) => <option key={m.device} value={m.device}>{motorName(m)}</option>)}</optgroup>)}</select></label>
    <label>Read <select aria-label="What to read" value={form.detector} onChange={(e) => set({ detector: e.target.value })}>
      {setup?.detectors.map((d) => <option key={d.key} value={d.key} disabled={!!d.why}>{d.name}{d.why && ` (${d.why.toLowerCase()})`}</option>)}</select></label>
    <div className="choices" role="group" aria-label="Kind of scan">
      <button type="button" aria-pressed={relative} onClick={() => set({ mode: 'rel' })}>Around where it is</button>
      <button type="button" aria-pressed={!relative} disabled={huber} title={huber ? 'The coarse stage is scanned around where it is' : undefined} onClick={() => set({ mode: 'abs' })}>From one position to another</button>
    </div>
    <div className="sizes">
      {relative ? field('width', 'Range') : <>{field('start', 'From')}{field('stop', 'To')}</>}
      {field('points', 'Points', { step: 1, min: 2 }, '')}
    </div>
    <label>Name <input aria-label="Name of the alignment scan" value={form.name} maxLength={128} placeholder="alignment" onChange={(e) => set({ name: e.target.value })} /></label>
    {form.first != null && <p className="first" role="status">Starts by moving {motorName(motor)} to {form.first} {unit}. This goes through the queue.
      <button type="button" onClick={() => set({ first: null, uid: null })}>Do not move first</button></p>}
    <div className="actions">
      <button type="button" className="primary" disabled={busy || !ready || !!wrong || form.first != null} title={form.first != null ? 'Moving first goes through the queue' : undefined}
        onClick={() => send(true)}>Scan now</button>
      <button type="button" disabled={busy || !!wrong} onClick={() => send(false)}>Add to the queue</button>
    </div>
    {wrong && <small role="status">{wrong}</small>}
    <small>{Number.isFinite(step) && step > 0 && !wrong && `${points} points, ${show(step, step * 10)} ${unit} apart. `}Uses the present exposure time. A scan around where it is returns there.</small>
    {notice && <p role="status">{notice}</p>}
    <Outcome command={command} />
  </section>;
}
