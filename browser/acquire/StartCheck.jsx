import React, { useState } from 'react';
import { request } from './app';
import { useCheckWait } from './checkFirst';
import NightCheck from './NightCheck';
import { HelpLink } from '../help/topic';

const minutes = (s) => (s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`);
const some = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

// Before Start: look at what the waiting queue does about positions nobody looked at and where it waits for a person. Nothing to say, nothing asked.
export async function look(state, setCheck, proceed) {
  try {
    const [found, waits] = await Promise.all(['summary', 'waits'].map(async (action) => (await request('night-check', undefined, 'POST', { action })).json()));
    if (found.never > 0 || found.stops > 0) setCheck({ ...found, line: waits.line, proceed });
    else proceed();
  } catch {
    proceed(); // the question is an extra: Start still asks its own
  }
}

// One question, asked once, with the ways to go on. Each way starts the queue: nothing more is asked afterwards.
export default function StartCheck({ found, state, close }) {
  const [busy, setBusy] = useState(false), [notice, setNotice] = useState(''), [wait, setWait] = useCheckWait();
  const { never, positions, worked, taken, bars, stops, tour } = found, seconds = found.can_time_out ? wait * 60 : 0;
  async function add(action) {
    setBusy(true);
    setNotice('');
    try {
      const reply = await (await request('night-check', undefined, 'POST', { action, expected: state.queue_revision, seconds })).json();
      close();
      found.proceed(true, reply.expected);
    } catch (err) {
      setNotice(err.message);
      setBusy(false);
    }
  }
  return <div className="shutter-question start-check" role="alertdialog" aria-label="Before you start">
    {never > 0 && <><strong>{never} of {positions} positions were never looked at.</strong>
      <span>If a bar sits differently from the list, those films are missed. ({worked} worked out, {taken} taken over from others.)<HelpLink id="to-confirm" title="What worked out and taken over mean" /></span></>}
    {stops > 0 && <span className="waits">{found.line || `The queue waits ${stops} times for Go.`}</span>}
    {never > 0 && bars.length > 0 && <div className="actions">
      <button className="primary" disabled={busy} onClick={() => add('tour')}>Look at the first film of each bar, then start</button>
      <small>A tour of {some(bars.length, 'bar')}: {some(tour.exchanges, 'exchange')}, about {minutes(tour.seconds)} of exchanges. It stops at each film for you and waits for Start.</small></div>}
    {never > 0 && bars.length > 0 && !stops && <div className="actions">
      <button disabled={busy} onClick={() => add('stops')}>Stop at the first film of each bar, then start</button>
      <small>It waits {some(bars.length, 'time')} during the night for Go.{found.can_time_out ? <> It goes on by itself after <input type="number" min="1" max="600" aria-label="Minutes until it goes on by itself" value={wait || 10} onChange={(e) => setWait(Math.max(1, +e.target.value || 10))} /> min if nobody answers.</>
        : ' It waits until somebody presses Go: the worker cannot go on by itself yet.'}</small></div>}
    <small>If a bar went in the other way round, say so on Samples or Camera: “This bar is the other way round…”.</small>
    {notice && <span role="alert">{notice}</span>}
    <div className="actions">
      <button disabled={busy} onClick={() => { close(); found.proceed(true); }}>{never > 0 ? 'Start as it is' : 'Start'}</button>
      <button onClick={close}>Do not start</button>
    </div>
    <NightCheck label="Check the whole night first" />
  </div>;
}
