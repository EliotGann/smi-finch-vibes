import React, { useState } from 'react';
import { request } from './app';
import { useCheckWait } from './checkFirst';

const minutes = (s) => (s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`);
const some = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

// Before Start: look at what the waiting queue does about positions nobody looked at. Nothing to say, nothing asked.
export async function look(state, setCheck, proceed) {
  try {
    const found = await (await request('night-check', undefined, 'POST', { action: 'summary' })).json();
    if (found.never > 0 || found.stops > 0) setCheck({ ...found, proceed });
    else proceed();
  } catch {
    proceed(); // the question is an extra: Start still asks its own
  }
}

// One sentence, and three ways: look at the first film of each bar now, stop at the first film of each bar, or start as it is.
export default function StartCheck({ found, state, close }) {
  const [busy, setBusy] = useState(false), [notice, setNotice] = useState(''), [wait, setWait] = useCheckWait();
  const { never, positions, worked, taken, bars, stops, tour } = found, seconds = found.can_time_out ? wait * 60 : 0;
  async function add(action) {
    setBusy(true);
    setNotice('');
    try {
      const reply = await (await request('night-check', undefined, 'POST', { action, expected: state.queue_revision, seconds })).json();
      setNotice(action === 'tour' ? `A tour of ${some(reply.bars, 'bar')} is in front of the queue, ${some(reply.exchanges, 'exchange')} in all. Press Start when you are ready.`
        : `${some(reply.added, 'stop')} added. Press Start when you are ready.`);
    } catch (err) {
      setNotice(err.message);
      setBusy(false);
    }
  }
  const done = notice.endsWith('ready.');
  return <div className="shutter-question start-check" role="alertdialog" aria-label="Before you start">
    {never > 0 && <><strong>{never} of {positions} positions were never looked at.</strong>
      <span>If a bar sits differently from the list, those films are missed. ({worked} worked out, {taken} taken over from others.)</span></>}
    {stops > 0 && <span>The queue waits {stops} times at the first film of a bar for Go{found.by_itself?.length ? `, and goes on by itself after ${found.by_itself.map((s) => `${Math.round(s / 60)} min`).join(' or ')} if nobody answers` : ', for as long as it takes'}.</span>}
    {never > 0 && bars.length > 0 && !done && <div className="actions">
      <button className="primary" disabled={busy} onClick={() => add('tour')}>Look at the first film of each bar now</button>
      <small>A tour of {some(bars.length, 'bar')}: {some(tour.exchanges, 'exchange')}, about {minutes(tour.seconds)} of exchanges, and it stops at each film for you.</small></div>}
    {never > 0 && bars.length > 0 && !stops && !done && <div className="actions">
      <button disabled={busy} onClick={() => add('stops')}>Stop at the first film of each bar</button>
      <small>It waits {some(bars.length, 'time')} during the night.{found.can_time_out ? <> It goes on by itself after <input type="number" min="1" max="600" aria-label="Minutes until it goes on by itself" value={wait || 10} onChange={(e) => setWait(Math.max(1, +e.target.value || 10))} /> min if nobody answers.</>
        : ' It waits until somebody presses Go: the worker cannot go on by itself yet.'}</small></div>}
    <small>If a bar went in the other way round, say so on Samples or Camera: “This bar is the other way round…”.</small>
    {notice && <span role="status">{notice}</span>}
    <div className="actions">
      {!done && <button disabled={busy} onClick={() => { close(); found.proceed(); }}>{never > 0 ? 'Start as it is' : 'Start'}</button>}
      <button onClick={close}>{done ? 'Close' : 'Do not start'}</button>
    </div>
  </div>;
}
