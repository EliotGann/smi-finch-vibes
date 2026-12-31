import React, { useState } from 'react';
import { openRun } from '../windows';
import { fatesOf } from './sampleData';

const WORSE = { failed: 'The scan failed.', stopped: 'The scan was stopped.', 'without beam': 'There was no beam.' };
// What an alignment scan looked for, from the motor it moved.
const looked = (motors = []) => (/(^|_)y$/.test(motors[0]) ? 'height' : /th|theta|phi|chi/.test(motors[0]) ? 'angle' : motors[0] || 'scan');

export function problemsOf(samples = [], state) {
  const fates = fatesOf(state);
  return samples.flatMap((s) => {
    const fate = fates[s.id];
    if (s.aligned && !s.aligned.ok) return [{ sample: s, why: 'Its surface could not be aligned, so it was not measured.', detail: s.aligned.problem, at: s.aligned.at, runs: s.aligned.runs || [], uid: fate?.word === 'not aligned' ? fate.uid : null }];
    return fate && WORSE[fate.word] ? [{ sample: s, why: WORSE[fate.word], at: fate.at, view: fate.run, uid: fate.uid }] : [];
  });
}

// Everything that did not work, to go through when the queue is done: look at the sample, look at its scans, do it again.
export default function Problems({ bookmarks, state, request, goto, why, busy }) {
  const [working, setWorking] = useState(''), [notice, setNotice] = useState('');
  const found = problemsOf(bookmarks.samples, state), fates = fatesOf(state);
  if (!found.length) return notice ? <p role="status">{notice}</p> : null;
  async function run(id, task) {
    setWorking(id);
    setNotice('');
    try {
      setNotice((await task()) || '');
    } catch (err) {
      setNotice(err.message);
    } finally {
      setWorking('');
    }
  }
  const again = (p) => run(p.sample.id, async () => {
    const reply = await (await request('queue-repeat', undefined, 'POST', { uid: p.uid, confirmed: true })).json();
    return reply.message;
  });
  return <details className="problems" open={found.length < 7}>
    <summary><b>To look at again: {found.length} {found.length === 1 ? 'sample' : 'samples'}</b></summary>
    <ul>{found.map((p) => { const s = p.sample, there = s.holder_id === bookmarks.mounted; return <li key={s.id}>
      <div><b>{s.name}</b>{s.holder && <small> on {s.holder}</small>}{p.at > 0 && <small> · {new Date(p.at * 1000).toLocaleString([], { weekday: 'short', hour: '2-digit', minute: '2-digit' })}</small>}
        <div>{p.why}{p.detail && <small title={p.detail}> {p.detail.slice(0, 140)}</small>}</div></div>
      <div className="actions">
        <button disabled={busy || Boolean(why) || !there} title={!there ? `Put ${s.holder || 'its holder'} on the stage first` : why || 'Moves the stage to the sample and opens the camera page'} onClick={() => run(s.id, () => goto(s))}>Go to it</button>
        {p.runs?.map((r, i) => <button key={r.uid} title={`Shows the curve of alignment scan ${r.scan_id ?? ''} in the Analysis window`} onClick={() => openRun(r.uid, 'Primary')}>{i + 1}. {looked(r.motors)}</button>)}
        {p.view && <button onClick={() => openRun(p.view)}>View the scan</button>}
        {fates[s.id]?.word === 'waiting' && <small>waits in the queue</small>}
        {p.uid && <button disabled={working === s.id || !there} title={there ? 'Adds it to the queue once more. A film is aligned again first' : `Put ${s.holder || 'its holder'} on the stage first`} onClick={() => again(p)}>{p.runs ? 'Align and measure again' : 'Measure again'}</button>}
        {p.runs && <button className="quiet-link" title="Takes it off this list. The sample then counts as not aligned yet" onClick={() => run(s.id, async () => { await bookmarks.edit({ op: 'realign', samples: [s.id] }); })}>Done with it</button>}
      </div></li>; })}</ul>
    {found.some((p) => p.runs?.length) && <small>The numbered buttons show the curves of the alignment, in order. A good one has a clear step or peak, not at its ends.</small>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}
