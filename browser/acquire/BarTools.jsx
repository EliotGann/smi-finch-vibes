import React, { useState } from 'react';
import { hasPosition, version } from './sampleData';

function useRun() {
  const [busy, setBusy] = useState(false), [notice, setNotice] = useState('');
  return [busy, notice, setNotice, async (task) => {
    setBusy(true);
    setNotice('');
    try {
      await task();
    } catch (err) {
      setNotice(err.message);
    } finally {
      setBusy(false);
    }
  }];
}

// Positions that nobody has seen, from a list or worked out: the stage goes through them one by one.
export function CheckPositions({ list, holder, edit, request, why, going, place, measure }) {
  const [at, setAt] = useState(null), [finished, setFinished] = useState(false), [busy, notice, , run] = useRun();
  const open = list.filter((s) => hasPosition(s) && s.md.to_confirm), now = open.find((s) => s.id === at) || null, next = open.find((s) => s.id !== at);
  if (!open.length) {
    return finished ? <div className="check-positions" role="status"><span>All {list.filter(hasPosition).length} positions on {holder} are confirmed.</span>
      <button className="primary" onClick={() => measure(list.filter(hasPosition))}>Measure them…</button><button onClick={() => setFinished(false)}>Close</button></div> : null;
  }
  const go = async (s) => {
    await request('bookmark', undefined, 'POST', { op: 'goto', holder_id: s.holder_id, ...version(s) });
    setAt(s.id);
  };
  const right = () => run(async () => {
    await edit({ op: 'confirm', samples: [version(now)] });
    if (next) await go(next);
    else {
      setAt(null);
      setFinished(true);
    }
  });
  const rest = () => window.confirm(`Confirm the other ${open.length} without looking? Do this only when the ones you saw were all right.`) && run(async () => {
    await edit({ op: 'confirm', samples: open.map(version) });
    setAt(null);
    setFinished(true);
  });
  return <div className="check-positions" role="group" aria-label="Check positions">
    {now ? <>
      <span>{going ? <>Going to <b>{now.name}</b>…</> : <>Is <b>{now.name}</b> in the beam?</>} ({open.length} left) <small>The cross in the picture marks the beam.</small></span>
      <button className="primary" disabled={busy || Boolean(why)} title={why} onClick={right}>{next ? 'Yes, go to the next' : 'Yes, that was the last'}</button>
      {open.length > 2 && <button disabled={busy} onClick={rest}>Yes to all the rest…</button>}
      <button disabled={busy} title="Then click its right place in the picture" onClick={() => place(now.id)}>No, place it again</button>
      <button onClick={() => setAt(null)}>Stop</button>
    </> : <>
      <span>Nobody has seen {open.length === 1 ? `the position of ${open[0].name}` : `${open.length} of these positions`} yet.</span>
      <button disabled={busy || Boolean(why)} title={why || 'Moves the stage to each one in turn, so that you can look at it'} onClick={() => run(() => go(open[0]))}>Go through {open.length === 1 ? 'it' : 'them'}</button>
    </>}
    {notice && <small role="alert">{notice}</small>}
  </div>;
}

// When the whole bar sits differently from the list.
export default function ShiftBar({ list, holder, edit }) {
  const [shift, setShift] = useState(null), [busy, notice, setNotice, run] = useRun(), placed = list.filter(hasPosition);
  if (!placed.length) return null;
  const apply = () => run(async () => {
    const by = Object.fromEntries([['piezo_x', +shift.x], ['piezo_y', +shift.y]].filter(([, v]) => v));
    await edit({ op: 'shift', samples: placed.map(version), by });
    setShift(null);
    setNotice(`${placed.length} positions shifted. Look at the first and the last on the camera.`);
  });
  return <section className="bar-tools" aria-label="Shift the bar">
    {shift ? <div className="shift-all sizes">
      <span>Shift all {placed.length} positions of {holder} by</span>
      {['x', 'y'].map((a) => <label key={a}><input type="number" step="any" aria-label={`Shift in ${a.toUpperCase()} (µm)`} value={shift[a]} onChange={(e) => setShift({ ...shift, [a]: e.target.value })} /> µm in {a.toUpperCase()}</label>)}
      <button className="primary" disabled={busy || !(+shift.x || +shift.y)} onClick={apply}>Shift</button><button onClick={() => setShift(null)}>Cancel</button>
      <small>Or place one sample again on the camera: Finch then offers to shift the others by the same.</small>
    </div> : <button className="quiet-link" title="When the whole bar sits differently from the list" onClick={() => setShift({ x: '0', y: '0' })}>Shift the whole bar…</button>}
    {notice && <small role="status">{notice}</small>}
  </section>;
}
