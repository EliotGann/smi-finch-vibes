import React, { useState } from 'react';
import { hasPosition } from './sampleData';
import { some } from './useMany';
import { askOthers } from './owner';

const ORDER = ['done', 'failed', 'stopped', 'not aligned', 'without beam', 'running', 'waiting', 'never planned'];
const DONE = ['done'], BUSY = ['running', 'waiting'];

export function statusOf(sample, fates, scans) {
  if (sample.md.gone) return 'fell off';
  const fate = fates?.[sample.id]?.word;
  if (fate === 'measured') return 'done';
  if (fate) return fate;
  return scans?.[sample.id] > 0 ? 'done' : 'never planned';
}

const clock = (at) => at > 0 ? new Date(at * 1000).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false }) : '';

// For the morning and the hand-over: each sample of every bar is done, failed, stopped, waiting or never planned.
export default function DoneOverview({ samples, holders, fates, scans, measure, close }) {
  const [open, setOpen] = useState(null), [todo, setTodo] = useState(true);
  const rows = samples.map((s) => ({ s, status: statusOf(s, fates, scans) }));
  const count = (list) => Object.fromEntries(ORDER.map((k) => [k, list.filter((r) => r.status === k).length]));
  const total = count(rows);
  const bars = [...holders].sort((a, b) => (a.place || 99) - (b.place || 99)).map((h) => ({ h, list: rows.filter((r) => r.s.holder_id === h.id) })).filter((b) => b.list.length);
  const loose = rows.filter((r) => !r.s.holder_id);
  const missing = rows.filter((r) => !DONE.includes(r.status) && !BUSY.includes(r.status) && r.status !== 'fell off' && r.s.holder_id && hasPosition(r.s));
  const unplaced = rows.filter((r) => !DONE.includes(r.status) && !BUSY.includes(r.status) && r.status !== 'fell off' && r.s.holder_id && !hasPosition(r.s)).length;
  const shown = todo ? bars.filter((b) => b.list.some((r) => !DONE.includes(r.status) && r.status !== 'fell off')) : bars;
  const cols = ORDER.filter((k) => total[k]);
  const words = (c) => ORDER.filter((k) => c[k]).map((k) => `${c[k]} ${k}`).join(', ');
  return <section className="done-overview" aria-label="What is done">
    <div className="actions"><b>What is done</b><button onClick={close}>Close</button></div>
    <p role="status">{some(rows.length, 'sample')} on {some(bars.length, 'bar')}{loose.length ? ` and ${loose.length} on none` : ''}: {words(total) || 'nothing yet'}.</p>
    <div className="actions">
      <label className="check"><input type="checkbox" checked={todo} onChange={(e) => setTodo(e.target.checked)} /> Only what is still to do</label>
      <button className="primary" disabled={!missing.length} title={missing.length ? 'Chooses them and opens the plan with the measurement settings you used last. Nothing is added before you press Add' : 'Everything with a position is done, waiting or running'}
        onClick={() => askOthers(missing.map((r) => r.s), 'Add what is missing to the queue?') && measure(missing.map((r) => r.s))}>Add what is missing to the queue… ({missing.length})</button>
      {!missing.length && <small className="why">Nothing with a position is missing.</small>}
      {unplaced > 0 && <small className="why">{some(unplaced, 'sample')} on bars have no position yet and cannot be measured.</small>}
    </div>
    <div className="sample-table preview"><table>
      <thead><tr><th>Bar</th>{bars.some((b) => b.h.owner) && <th>Whose</th>}<th>Samples</th>{cols.map((k) => <th key={k}>{k}</th>)}</tr></thead>
      <tbody>{shown.map(({ h, list }) => { const c = count(list); return <React.Fragment key={h.id}>
        <tr onClick={() => setOpen(open === h.id ? null : h.id)} aria-expanded={open === h.id}><td><b>{open === h.id ? '▾' : '▸'} {h.name}</b>{h.place ? <small> place {h.place}</small> : ''}</td>{bars.some((b) => b.h.owner) && <td>{h.owner}</td>}<td>{list.length}</td>{cols.map((k) => <td key={k}>{c[k] || ''}</td>)}</tr>
        {open === h.id && list.filter((r) => !todo || !DONE.includes(r.status)).map((r) => <tr key={r.s.id} className="sub"><td>{r.s.name}</td><td colSpan={2}>{r.status}</td><td colSpan={Math.max(1, cols.length - 1)}>{clock(fates?.[r.s.id]?.at)}</td></tr>)}
      </React.Fragment>; })}
      {loose.length > 0 && <tr><td>No bar</td>{bars.some((b) => b.h.owner) && <td />}<td>{loose.length}</td>{cols.map((k) => <td key={k}>{count(loose)[k] || ''}</td>)}</tr>}</tbody>
    </table></div>
    {!shown.length && <p>{bars.length ? 'Everything on the bars is done.' : 'No sample is on a bar yet.'}</p>}
  </section>;
}
