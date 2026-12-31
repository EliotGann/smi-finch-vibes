import React, { useState } from 'react';
import { hasPosition, version } from './sampleData';

// For positions that nobody has seen, from a list or worked out: go through them one by one, and move them all when the bar sits differently.
export default function BarTools({ list, holder, edit, request, ready, why, camera, placing }) {
  const [at, setAt] = useState(null), [shift, setShift] = useState(null), [busy, setBusy] = useState(false), [notice, setNotice] = useState('');
  const placed = list.filter(hasPosition), open = placed.filter((s) => s.md.to_confirm);
  const now = at && (open.find((s) => s.id === at) || null), next = open.find((s) => s.id !== at);
  if (!placed.length) return null;
  async function run(task) {
    setBusy(true);
    setNotice('');
    try {
      await task();
    } catch (err) {
      setNotice(err.message);
    } finally {
      setBusy(false);
    }
  }
  const go = async (s) => {
    camera();
    await request('bookmark', undefined, 'POST', { op: 'goto', holder_id: s.holder_id, ...version(s) });
    setAt(s.id);
  };
  const right = () => run(async () => {
    await edit({ op: 'confirm', samples: [version(now)] });
    if (next) await go(next);
    else setAt(null);
  });
  const apply = () => run(async () => {
    const by = Object.fromEntries([['piezo_x', +shift.x], ['piezo_y', +shift.y]].filter(([, v]) => v));
    await edit({ op: 'shift', samples: placed.map(version), by });
    setShift(null);
    setNotice(`${placed.length} positions shifted. Look at the first and the last on the camera.`);
  });
  return <section className="bar-tools" aria-label="Positions of the bar">
    {open.length > 0 && (now ? <div className="check-positions">
      <span>Is <b>{now.name}</b> in the beam? ({open.length} left)</span>
      <button className="primary" disabled={busy || !ready} title={why} onClick={right}>{next ? 'Yes, go to the next' : 'Yes, that was the last'}</button>
      <button disabled={busy} title="Click its right place in the picture" onClick={() => { camera(); placing.choose(now.id); }}>No, place it again</button>
      <button onClick={() => setAt(null)}>Stop</button>
    </div> : <button disabled={busy || !ready} title={why || 'Moves the stage to each position in turn, so that you can look at it on the camera'} onClick={() => run(() => go(open[0]))}>
      Check {open.length === 1 ? 'the position' : `the ${open.length} positions`} on the camera…</button>)}
    {shift ? <div className="shift-all sizes">
      <span>Shift all {placed.length} positions of {holder} by</span>
      {['x', 'y'].map((a) => <label key={a}><input type="number" step="any" aria-label={`Shift in ${a.toUpperCase()} (µm)`} value={shift[a]} onChange={(e) => setShift({ ...shift, [a]: e.target.value })} /> µm in {a.toUpperCase()}</label>)}
      <button className="primary" disabled={busy || !(+shift.x || +shift.y)} onClick={apply}>Shift</button><button onClick={() => setShift(null)}>Cancel</button>
      <small>Or place one sample again on the camera: Finch then offers to shift the others by the same.</small>
    </div> : <button className="quiet-link" title="When the whole bar sits differently from the list" onClick={() => setShift({ x: '0', y: '0' })}>Shift the whole bar…</button>}
    {notice && <small role="status">{notice}</small>}
  </section>;
}
