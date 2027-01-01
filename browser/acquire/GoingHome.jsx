import React, { useEffect, useState } from 'react';
import { useCheckWait } from './checkFirst';

const when = (at) => new Date(at * 1000).toLocaleString([], { weekday: 'short', hour: '2-digit', minute: '2-digit', hour12: false });

export function useHandover(request) {
  const [found, setFound] = useState(null);
  useEffect(() => {
    const controller = new AbortController();
    let timer;
    async function look() {
      try {
        const next = await (await request('handover-state', controller.signal)).json();
        if (!controller.signal.aborted) setFound(next);
      } catch { /* the next look tries again */ }
      if (!controller.signal.aborted) timer = setTimeout(look, 5000);
    }
    look();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [request]);
  return [found, async (body) => setFound(await (await request('going-home', undefined, 'POST', body)).json())];
}

export function leftWords(left) {
  const c = left?.counts || {};
  return Object.entries(c).map(([k, n]) => `${n} ${k}`).join(', ');
}

// What is left, or that nothing is: "36 done" under the words "Still to do" read as a contradiction.
export function todo(left) {
  const open = Object.entries(left?.counts || {}).filter(([k]) => k !== 'done');
  const done = left?.counts?.done;
  return open.length ? `Still to do: ${open.map(([k, n]) => `${n} ${k}`).join(', ')}${done ? `; ${done} done` : ''}.` : done ? `Everything is done: ${done} films.` : 'Nothing known about what is left.';
}

// For whoever comes next: what was left, in the words of the one who went home. It stays until somebody has read it.
export function MorningNote({ request }) {
  const [found, act] = useHandover(request), note = found?.note;
  if (!note || note.read_by) return null;
  const odd = Object.entries(note.left?.names || {}).map(([k, v]) => `${k}: ${v.join(', ')}`).join('; ');
  return <div className="morning-note" role="status">
    <b>A note for the morning</b> from {note.who}, {when(note.at)}{note.text ? `: “${note.text}”` : '.'}
    {note.left && <small> {todo(note.left)}{odd ? ` ${odd}.` : ''}</small>}
    {note.steps?.length > 0 && <small> Going home: {note.steps.join('; ')}.</small>}
    <button onClick={() => act({ action: 'read' })}>I have read it</button>
  </div>;
}

// One button for the evening: stop after this film or let the night run, close the shutter when it has stopped, bring the bar back, and a note.
// What will stop a night that nobody is there for: the waits for Go, in one line, and what to do with them.
function useWaits(request, active) {
  const [waits, setWaits] = useState(null);
  useEffect(() => {
    if (!active) return undefined;
    let timer, gone = false;
    async function look() {
      try {
        const next = await (await request('night-check', undefined, 'POST', { action: 'waits' })).json();
        if (!gone) setWaits(next);
      } catch { /* the next look tries again */ }
      if (!gone) timer = setTimeout(look, 10000);
    }
    look();
    return () => { gone = true; clearTimeout(timer); };
  }, [request, active]);
  return waits;
}

export default function GoingHome({ request }) {
  const [found, act] = useHandover(request), [stop, setStop] = useState('after'), [shutter, setShutter] = useState(true), [bar, setBar] = useState(true), [note, setNote] = useState('');
  const [busy, setBusy] = useState(false), [problem, setProblem] = useState(''), [how, setHow] = useState(''), [minutes] = useCheckWait();
  const home = found?.home, waits = useWaits(request, !home?.running);
  const hard = (waits?.waits || []).filter((w) => !w.seconds), ask = stop === 'run' && (hard.length > 0 || waits?.running?.waiting);
  async function go() {
    setBusy(true);
    setProblem('');
    try {
      await act({ action: 'go', stop, shutter, bar: bar && found?.exchanger, note, ...(ask ? { waits: how, seconds: (minutes || 10) * 60 } : {}) });
      setNote('');
    } catch (err) {
      setProblem(err.message);
    } finally {
      setBusy(false);
    }
  }
  return <section aria-label="Going home" className="going-home">
    <h2>Going home</h2>
    {home?.running || home?.steps ? <>
      <p role="status"><b>{home.running ? 'Going home is under way.' : 'Done.'}</b> {home.message}</p>
      <ul>{home.steps.map((s, i) => <li key={i}>{s.done ? '✓' : home.running ? '…' : '✗'} {s.text}{s.message ? ` (${s.message})` : ''}</li>)}</ul>
    </> : null}
    {!home?.running && <>
      <label className="choice"><input type="radio" name="home-stop" checked={stop === 'after'} onChange={() => setStop('after')} /> Stop after this film (what waits stays in the queue)</label>
      <label className="choice"><input type="radio" name="home-stop" checked={stop === 'run'} onChange={() => setStop('run')} /> Let the night run, and do the rest when the queue is empty</label>
      {ask && <fieldset className="waits-ask"><legend>{[waits.running?.waiting && waits.running.text, waits.line].filter(Boolean).join(' ')}</legend>
        {waits.hand > 0 && <small>{waits.hand} {waits.hand === 1 ? 'stop needs' : 'stops need'} somebody to change a bar by hand. Going home cannot cancel {waits.hand === 1 ? 'it' : 'them'}.</small>}
        <label className="choice"><input type="radio" name="home-waits" checked={how === 'skip'} onChange={() => setHow('skip')} /> Go on without looking: the waits for Go are taken out</label>
        <label className="choice" title={waits.can_time_out ? '' : 'The worker’s wait for Go has no time limit yet'}><input type="radio" name="home-waits" disabled={!waits.can_time_out} checked={how === 'time'} onChange={() => setHow('time')} /> Go on by itself after {minutes || 10} min{waits.can_time_out ? '' : ' (the worker cannot do this yet)'}</label>
        <label className="choice"><input type="radio" name="home-waits" checked={how === 'leave'} onChange={() => setHow('leave')} /> Leave it: the night waits until somebody presses Go</label></fieldset>}
      <label className="choice"><input type="checkbox" checked={shutter} onChange={(e) => setShutter(e.target.checked)} /> Close the photon shutter when it has stopped</label>
      <label className="choice" title={found?.exchanger ? '' : 'There is no sample exchanger here'}><input type="checkbox" disabled={!found?.exchanger} checked={bar && Boolean(found?.exchanger)} onChange={(e) => setBar(e.target.checked)} /> Bring the bar back to its place when nothing runs{!found?.exchanger && <small className="why"> (no sample exchanger here)</small>}</label>
      <label>A note for the morning <textarea aria-label="A note for the morning" rows={2} maxLength={1000} placeholder="Such as: bar 4 went in the other way round; stopped at 02:10" value={note} onChange={(e) => setNote(e.target.value)} /></label>
      <div className="actions"><button className="primary" disabled={busy || (ask && !how)} title={ask && !how ? 'Choose what the waits do' : ''} onClick={go}>Go home</button>
        <small>Finch does this by itself, also when this window is closed. The note is shown to the next person until it is read.</small></div>
      {problem && <p role="alert">{problem}</p>}
    </>}
  </section>;
}
