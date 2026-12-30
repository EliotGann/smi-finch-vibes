import React, { useState } from 'react';
import { request } from './app';

export const duration = (s) => (s < 90 ? `${Math.round(s)} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`);
const scans = (n) => `${n} ${n === 1 ? 'scan' : 'scans'}`;

export function itemText(item) {
  if (!item) return '';
  return [item.sample, item.what || item.name].filter(Boolean).join(': ');
}

// What runs, what waits, and how to start and stop it, on every page of Control. Always as high, so that nothing jumps.
export default function QueueBar({ state, status, navigate }) {
  const [busy, setBusy] = useState(false), [notice, setNotice] = useState('');
  if (!state?.queue_enabled) return null;
  const can = (action) => !busy && !state.errors?.queue && state.queue_actions?.includes(action);
  async function send(action, question) {
    if (question && !window.confirm(question)) return;
    setBusy(true);
    setNotice('');
    try {
      const expected = action === 'start' ? state.queue_revision : 'any';
      await request('queue-action', undefined, 'POST', { action, expected });
    } catch (err) {
      setNotice(err.message);
    } finally {
      setBusy(false);
    }
  }
  const waiting = (state.queue || []).filter((i) => i.data), left = waiting.reduce((sum, i) => sum + (i.seconds || 0), 0);
  // The list has at most 100 items, so beyond that only the number of items is known.
  const more = !state.count ? '' : state.count > 100 ? `${state.count} steps waiting` : waiting.length
    ? `${scans(waiting.length)} waiting${left ? `, ${duration(left)} of exposure` : ''}` : `${state.count} ${state.count === 1 ? 'step' : 'steps'} waiting`;
  const running = state.running_item, name = itemText(running), paused = state.re === 'paused';
  const dim = status && (!(status.ring_current > 1) ? 'There is no beam in the ring, so images taken now are empty.'
    : status.shutters?.photon === 'closed' ? 'The photon shutter is closed, so images taken now are empty. It opens on the Camera page.' : '');
  const dark = running?.data && !paused && dim;
  return <div className={`queue-bar ${paused ? 'paused' : running ? 'running' : state.count ? 'waiting' : ''}`} role="group" aria-label="Queue">
    {!state.connected ? <span>No connection to the queue.</span> : state.worker_open === false ? <span>The queue cannot run now. Ask beamline staff to open the worker.</span>
      : running ? <>
        <strong>{paused ? 'Paused' : 'Running'}</strong> <span className="queue-now" title={name}>{name}</span>
        <span>{[running.points > 1 && `${running.points} images`, running.seconds > 0 && duration(running.seconds), more && `then ${more}`].filter(Boolean).join(' · ')}</span>
        {paused ? <button className="primary" disabled={!can('resume')} onClick={() => send('resume', dim && `Continue without beam?\n\n${dim}`)}>Continue</button>
          : state.pause_pending ? <><em>Pausing after this image…</em><button disabled={!can('pause-immediate')} onClick={() => send('pause-immediate')}>Pause at once</button></>
            : <button disabled={!can('pause-deferred')} onClick={() => send('pause-deferred')}>Pause</button>}
        {state.count > 0 && (state.stop_pending ? <><em>The queue stops after this.</em><button disabled={!can('cancel-stop')} onClick={() => send('cancel-stop')}>Carry on instead</button></>
          : !paused && <button disabled={!can('stop-after')} onClick={() => send('stop-after')}>Stop after this</button>)}
        <button className="risky" disabled={!can('stop-plan')} onClick={() => send('stop-plan',
          `Stop now?\n\n${name}\n\nImages taken so far are kept.${state.count ? ` What is waiting (${more}) stays in the queue and does not start by itself.` : ''}`)}>Stop now…</button>
      </> : state.count > 0 ? <>
        <strong>{state.autostart ? 'Starting' : 'Not started'}</strong> <span className="queue-now">{more}{waiting[0] && ` · first ${itemText(waiting[0])}`}</span>
        <button className="primary" disabled={!can('start')} onClick={() => send('start',
          `Start the queue now?\n\n${more}${waiting[0] ? `\nFirst: ${itemText(waiting[0])}` : ''}\n\nNew data goes to ${status?.proposal || 'an unknown proposal'}.`)}>Start</button>
      </> : <span>Nothing is running or waiting.{status?.shutters?.photon === 'open' && ' The photon shutter is open.'}</span>}
    {(state.count > 0 || running) && <button onClick={() => navigate('QueueServer')}>Show the queue</button>}
    {(notice || dark) && <span role="alert">{notice || dark}</span>}
  </div>;
}
