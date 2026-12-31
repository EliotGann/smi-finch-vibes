import React, { useState } from 'react';

const clock = (at) => new Date(at * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
const RESULT = { completed: 'done', stopped: 'stopped', aborted: 'stopped', failed: 'failed' };

export function resultOf(item) {
  if (item.dark) return { key: 'dark', text: `without beam: ${item.dark}` };
  if (item.unaligned && item.outcome === 'completed') return { key: 'unaligned', text: 'done, but its surface could not be aligned' };
  const word = RESULT[item.outcome] || item.outcome || 'unknown';
  return { key: word, text: word === 'failed' && item.message ? `failed: ${item.message.split('\n')[0].slice(0, 120)}` : word };
}

// What was measured, newest first, for whoever takes over: how it ended, and the way to do it again.
export default function QueueDone({ state, request, view }) {
  const [all, setAll] = useState(false), [notice, setNotice] = useState(''), [busy, setBusy] = useState('');
  const done = (state.history || []).filter((i) => i.data);
  if (!done.length) return null;
  const count = {};
  done.forEach((i) => { const { key } = resultOf(i); count[key] = (count[key] || 0) + 1; });
  const bad = [['dark', 'without beam'], ['unaligned', 'not aligned'], ['failed', 'failed'], ['stopped', 'stopped']].filter(([k]) => count[k]).map(([k, text]) => `${count[k]} ${text}`);
  async function repeat(item, confirmed) {
    setBusy(item.uid);
    setNotice('');
    try {
      const reply = await (await request('queue-repeat', undefined, 'POST', { uid: item.uid, confirmed })).json();
      if (reply.ask) {
        if (window.confirm(`${reply.ask.join('.\n\n')}.\n\nMeasure anyway?`)) return repeat(item, true);
      } else setNotice(reply.message);
    } catch (err) {
      setNotice(err.message);
    } finally {
      setBusy('');
    }
  }
  // The latest attempt of each scan counts: one that was repeated and worked is not offered again.
  const latest = new Map(), key = (i) => `${i.sample_id || i.sample}|${i.what}`;
  done.forEach((i) => { if (!latest.has(key(i))) latest.set(key(i), i); });
  const queued = new Set((state.queue || []).filter((i) => i.data).map(key));
  const missing = [...latest.values()].filter((i) => i.name === 'acquire_from_spec' && resultOf(i).key !== 'done' && !queued.has(key(i))).reverse();
  async function repeatAll() {
    if (!window.confirm(`Add these ${missing.length} scans to the queue again?\n\n${missing.slice(0, 8).map((i) => `${i.sample}: ${resultOf(i).text.slice(0, 40)}`).join('\n')}${missing.length > 8 ? '\n…' : ''}`)) return;
    setBusy('all');
    let added = 0;
    try {
      for (const item of missing) {
        await request('queue-repeat', undefined, 'POST', { uid: item.uid, confirmed: true });
        added += 1;
      }
      setNotice(`${added} scans are in the queue again.`);
    } catch (err) {
      setNotice(`${added} of ${missing.length} added. ${err.message}`);
    } finally {
      setBusy('');
    }
  }
  return <section aria-label="Measured" className="queue-table queue-done">
    <h2>Measured <small>{count.done || 0} done{bad.length > 0 && <b>, {bad.join(', ')}</b>}{done.length >= 40 && ', of the last hundred steps'}</small></h2>
    {missing.length > 0 && <button disabled={Boolean(busy)} onClick={repeatAll}>Repeat the {missing.length} that did not work…</button>}
    <table>
      <thead><tr><th>Ended</th><th>Sample</th><th>What</th><th>Result</th><th /></tr></thead>
      <tbody>{done.slice(0, all ? undefined : 12).map((i) => { const r = resultOf(i); return <tr key={i.uid} className={r.key === 'done' ? '' : 'trouble'}>
        <td>{i.finished > 0 && clock(i.finished)}</td><td>{i.sample || '—'}</td><td>{i.what}{i.scan_ids?.length > 0 && <small>scan {i.scan_ids[0]}</small>}</td>
        <td>{r.text}</td>
        <td>{i.run_uids?.length > 0 && view && <button className="quiet-link" onClick={() => view(i.run_uids[0])}>View</button>}
          {i.name === 'acquire_from_spec' && <button className={r.key === 'done' ? 'quiet-link' : ''} disabled={Boolean(busy)} title="Adds the same measurement to the queue, at the present position of the sample in the list" onClick={() => repeat(i)}>Repeat</button>}</td></tr>; })}</tbody>
    </table>
    {done.length > 12 && !all && <button onClick={() => setAll(true)}>Show all {done.length}</button>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
