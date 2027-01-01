import React, { useEffect, useRef, useState } from 'react';
import { request } from './app';
import { HelpLink } from '../help/topic';
import { openRun } from '../windows';
import { usePassing } from './usePassing';
import NoteControl from './NoteControl';
import StartCheck, { look } from './StartCheck';

export const duration = (s) => (s < 10 ? `${+s.toFixed(2)} s` : s < 90 ? `${Math.round(s)} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`);
export const STRAY = 'The fast shutter is open although nothing runs. It was opened in Phoebus or the console, so the beam hits the sample all the time.\n\nStart anyway? Cancel to close it first, with the button in the red bar.';
const scans = (n) => `${n} ${n === 1 ? 'scan' : 'scans'}`;

export function itemText(item) {
  if (!item) return '';
  return [item.sample, item.what || item.name].filter(Boolean).join(': ');
}

// What runs, what waits, and how to start and stop it, on every page of Control. Always as high, so that nothing jumps.
// The night stopped and scans still wait: in red over the whole width, because at 3 am nobody reads a status line.
function NightAlarm({ state, status, navigate }) {
  const [known, setKnown] = useState(''), last = state.history?.[0];
  const active = state.running_item || ['executing_queue', 'starting_queue'].includes(state.manager), scans = state.scans ?? (state.queue || []).filter((i) => i.data).length;
  const failed = last && !['completed', 'skipped', 'stopped', 'aborted', undefined, null].includes(last.outcome); // a Stop that somebody pressed is not an alarm
  if (active || !scans || !failed || last.uid === known || status?.exchange?.exchange) return null; // the banner of the exchanger says it when the exchanger stopped
  return <div className="night-alarm" role="alert"><strong>The night has stopped.</strong>
    <span>{last.name === 'exchange_holder' ? `The exchange to ${last.sample || 'the next bar'}` : itemText(last)} ended with “{last.outcome}”{last.message ? `: ${last.message.replace(/^\d+ failed: /, '')}` : ''}. {scans} {scans === 1 ? 'scan waits' : 'scans wait'} and none starts by itself. Nobody was told: look at it now.</span>
    <button onClick={() => navigate('QueueServer')}>Show the queue</button><button className="quiet-link" onClick={() => setKnown(last.uid)}>I know</button></div>;
}

function CutFilm({ state, status }) {
  const [gone, setGone] = useState(''), [problem, setProblem] = useState(''), last = state.history?.find((i) => i.data);
  const active = state.running_item || ['executing_queue', 'starting_queue'].includes(state.manager);
  const cut = last && last.name === 'acquire_from_spec' && ['stopped', 'aborted'].includes(last.outcome) && last.uid !== gone && !active
    && !(state.queue || []).some((i) => i.data && i.sample === last.sample && i.sample);
  if (!cut) return null;
  const name = last.sample || 'The last film';
  return <div className="cut-film" role="status"><span>Stop now cut {name} in the middle. It was not measured completely and it is not in the queue{status?.shutters?.photon === 'open' ? '. The photon shutter is open' : ''}.</span>
    <button className="primary" onClick={() => request('queue-repeat', undefined, 'POST', { uid: last.uid, confirmed: true, front: true }).then(() => setGone(last.uid), (err) => setProblem(err.message))}>Put {name} back in front</button>
    <button className="quiet-link" onClick={() => setGone(last.uid)}>Leave it out</button>{problem && <em className="why bad"> {problem}</em>}</div>;
}

export default function QueueBar({ state, status, navigate, staff }) {
  const [busy, setBusy] = useState(false), [notice, setNotice] = usePassing(), [asking, setAsking] = useState(false), [check, setCheck] = useState(null);
  const begin = useRef(null), [auto, setAuto] = useState(false), seen = useRef(null);
  // "Add and start now" on the Experiment page asks the same question as Start, once the new steps are in the queue.
  useEffect(() => {
    const ask = () => { seen.current = state?.queue_revision; setAuto(true); };
    window.addEventListener('smi:start', ask);
    return () => window.removeEventListener('smi:start', ask);
  });
  useEffect(() => {
    if (auto && state?.queue_revision !== seen.current) {
      setAuto(false);
      begin.current?.();
    }
  }, [auto, state?.queue_revision]);
  if (!state?.queue_enabled) return null;
  const held = status?.direct_beam; // nothing starts while staff hold the fast shutter open
  const can = (action) => !busy && !(held && ['start', 'resume'].includes(action)) && !(state.exchanging && ['start', 'resume'].includes(action)) && !state.errors?.queue && state.queue_actions?.includes(action);
  async function send(action, question, shutter, revision) {
    setAsking(false);
    if (question && !window.confirm(question)) return;
    setBusy(true);
    setNotice('');
    try {
      const expected = action === 'start' ? revision || state.queue_revision : 'any';
      await request('queue-action', undefined, 'POST', { action, expected, ...(shutter ? { shutter } : {}) });
    } catch (err) {
      setNotice(err.message);
    } finally {
      setBusy(false);
    }
  }
  const waiting = (state.queue || []).filter((i) => i.data), left = state.scan_seconds ?? waiting.reduce((sum, i) => sum + (i.seconds || 0), 0), scansLeft = state.scans ?? waiting.length;
  const more = !state.count ? '' : scansLeft
    ? `${scans(scansLeft)} waiting${left ? `, at least ${duration(left)}` : ''}` : `${state.count} ${state.count === 1 ? 'step' : 'steps'} waiting`;
  const running = state.running_item, name = itemText(running), paused = state.re === 'paused';
  // Only what the worker's console said about this item: no number without one.
  const done = state.progress?.uid === running?.uid && state.progress?.count > 0 && state.progress.count <= running.points ? state.progress.count : null;
  // The RunEngine itself pauses below 100 mA and carries on 10 minutes after 350 mA (suspenders in the profile).
  const low = status && !(status.ring_current >= 100), LOST = `There is no beam in the ring. ${status?.waits_for_beam ? 'What runs waits, and carries on by itself 10 minutes after the ring is back above 350 mA.' : 'The automatic pause is switched off, so images taken now are empty.'}`;
  const dim = status && (low ? LOST
    : status.shutters?.photon === 'closed' ? 'The photon shutter is closed, so images taken now are empty. It opens on the Camera page.' : '');
  const dark = running?.data && !paused && dim;
  // The suspenders watch the ring, not the photon shutter, so a queue that does not open it would measure nothing.
  const first = (state.queue || []).findIndex((i) => i.data);
  const unlit = first >= 0 && status?.shutters?.photon === 'closed' && !state.queue.slice(0, first).some((i) => i.name === 'shopen');
  // Opened in Phoebus or the console, which is their right; here it is worth a question.
  const stray = status?.shutters?.fast === 'open' && !held && !running && !status.scan;
  const between = !running && ['executing_queue', 'starting_queue'].includes(state.manager);
  const active = running || between, waits = !active && state.count > 0, last = state.history?.find((i) => i.data);
  const beamOn = status?.shutters?.photon === 'open' && 'The photon shutter is open.';
  const noBeam = low && 'There is no beam in the ring.';
  // Four places that never move: a press must not land on another button because the text or the scan changed.
  const exchanging = Boolean(status?.exchange?.exchange), arm = 'The sample exchanger is moving. Hold or Stop it with the buttons at the top of the page: this does not act on the arm.';
  const question = `Start the queue now?\n\n${more}${waiting[0] ? `\nFirst: ${itemText(waiting[0])}` : ''}\n\nNew data goes to ${status?.proposal || 'an unknown proposal'}.${status && !(status.ring_current > 1) ? '\n\nTHERE IS NO BEAM IN THE RING NOW, so images would be empty.' : ''}`;
  begin.current = () => (stray && !window.confirm(STRAY) ? null : look(state, setCheck, (asked, revision) => (unlit ? setAsking(true) : send('start', asked ? null : question, undefined, revision))));
  return <><div className={`queue-bar ${paused ? 'paused' : active ? 'running' : waits ? 'waiting' : ''}`} role="group" aria-label="Queue">
    <div className="queue-buttons">
      {paused ? <button className="primary" disabled={!can('resume')} onClick={() => send('resume', dim && `Continue without beam?\n\n${dim}`)}>Continue</button>
        : active ? state.pause_pending ? <button disabled={!can('pause-immediate') || exchanging} onClick={() => send('pause-immediate')} title={exchanging ? arm : 'Pause now, in the middle of an image if need be'}>Pause at once</button>
          : <button disabled={!can('pause-deferred') || exchanging} title={exchanging ? arm : 'Pause after the present image. Continue picks up from there'} onClick={() => send('pause-deferred')}>Pause</button>
          : <button className={waits ? 'primary' : ''} disabled={!can('start')} onClick={begin.current}>Start</button>}
      {state.stop_pending ? <button disabled={!can('cancel-stop')} onClick={() => send('cancel-stop')}>Carry on instead</button>
        : <button disabled={!can('stop-after')} title="Finish the running scan, then do not start the next" onClick={() => send('stop-after')}>Stop after this</button>}
      <button className="risky" title={exchanging ? arm : 'Stop the running scan at once. The film in progress is not kept as measured, and it does not stay in the queue'} disabled={!can('stop-plan') || exchanging} onClick={() => send('stop-plan',
        `Stop now?\n\n${name}\n\nImages taken so far are kept. This film is cut: it is not queued again by itself, and Finch offers to put it back in front.${state.count ? ` What is waiting (${more}) stays in the queue and does not start by itself.` : ''}`)}>Stop now…</button>
      <button onClick={() => navigate('QueueServer')}>Show the queue</button>
      <button className="quiet-link" title="Stop, close the shutter, bring the bar back and leave a note for the morning" onClick={() => navigate('QueueServer')}>Going home…</button>
      {!active && !waits && last?.run_uids?.[0] && last.outcome === 'completed' && <button className="primary" title="Shows the last scan in the Analysis window" onClick={() => openRun(last.run_uids[0])}>View scan</button>}
    </div>
    <div className="queue-text">
      <div>{!state.connected ? <span>No connection to the queue.</span> : state.worker_open === false ? <span>The queue cannot run now. Ask beamline staff to open the worker.</span>
        : active ? <><strong>{paused ? 'Paused' : 'Running'}</strong> <span className="queue-now" title={name}>{name || 'going to the next step'}</span></>
          : waits ? <><strong>{state.autostart ? 'Starting' : 'Not running'}</strong> <span className="queue-now">{more}{waiting[0] && ` · next ${itemText(waiting[0])}`}</span></>
            : <span>Nothing is running or waiting.{last && ` Last: ${itemText(last)}, ${last.outcome === 'completed' ? 'done' : `ended with “${last.outcome}”`}${last.finished ? ` at ${new Date(last.finished * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}` : ''}${last.scan_ids?.length ? `, scan ${last.scan_ids[0]}` : ''}.`}</span>}</div>
      <div className="second">{state.exchanging && waits && !active && !notice ? <span role="alert">Start waits: {state.idle_blocker}</span> : waits && state.other_bar && !notice ? <span role="alert">{state.other_bar}. Change it before you press Start.</span> : (notice || dark || noBeam) ? <span role="alert">{(notice.length > 60 ? '' : notice) || dark || noBeam}{(dark || noBeam) && !notice && <HelpLink id="no-beam" title="What to do when there is no beam" />}{active && more && !notice && ` then ${more}`}</span>
        : active ? <span>{[running?.points > 1 && (done != null ? `image ${done} of ${running.points}` : `${running.points} images`), running?.seconds > 0 && `at least ${duration(running.seconds)}`,
          more && `then ${more}`, state.pause_pending ? 'pausing after this image…' : state.stop_pending ? 'the queue stops after this' : paused && beamOn].filter(Boolean).join(' · ')}</span>
          : <span>{beamOn}{beamOn && !active && <button className="quiet-link" title="Closes the photon shutter now. Nothing runs" onClick={() => request('shutter', undefined, 'POST', { action: 'close' }).catch((err) => setNotice(err.message))}> Close it</button>}</span>}</div>
    </div>
    <NoteControl staff={staff} />
    {check && <StartCheck found={check} state={state} close={() => setCheck(null)} />}
    {notice.length > 60 && <div className="shutter-question" role="alertdialog" aria-label="Queue message"><span>{notice}</span><button onClick={() => setNotice('')}>Close</button></div>}
    {asking && waits && <div className="shutter-question" role="alertdialog" aria-label="The photon shutter is closed">
      <strong>The photon shutter is closed, and this queue does not open it.</strong>
      <span>{more}, first {itemText(waiting[0])}. New data goes to {status?.proposal || 'an unknown proposal'}.</span>
      <button className="primary" disabled={!can('start')} onClick={() => send('start', '', 'both')}>Open it, measure, close it at the end</button>
      <button disabled={!can('start')} onClick={() => send('start', '', 'open')}>Open it and leave it open</button>
      <button disabled={!can('start')} onClick={() => send('start')}>Start without beam</button>
      <button onClick={() => setAsking(false)}>Do not start</button>
    </div>}
  </div><NightAlarm state={state} status={status} navigate={navigate} /><CutFilm state={state} status={status} /></>;
}
