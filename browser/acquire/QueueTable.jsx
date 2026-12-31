import React, { useState } from 'react';
import { duration } from './QueueBar';
import { askOthers } from './owner';

// A step that takes data and the "go to" step before it are one row. Steps that take no data (shutter, heater, exposure)
// stay where they are, and rows move only among those next to each other, so a scan never crosses what it depends on.
export function groupRows(items) {
  const rows = [];
  let go = [];
  for (const item of items) {
    if (item.goes) {
      go.push(item);
      continue;
    }
    // The way back of an energy scan belongs to the way there.
    const there = rows.at(-1);
    if (item.again && !go.length && there?.data && !there.back && there.items.at(-1).sample_id === item.sample_id && there.items.at(-1).sample === item.sample) {
      there.items.push(item);
      there.back = true;
      continue;
    }
    rows.push({ items: [...go, item], data: item.data, go: go.length > 0 });
    go = [];
  }
  go.forEach((item) => rows.push({ items: [item], data: false, go: true }));
  let block = 0;
  return rows.map((row, i) => {
    if (!row.data) block += 1;
    const data = row.items.find((i) => i.data) || row.items.at(-1);
    return { ...row, block: row.data ? block : -1, key: row.items[0].uid, uids: row.items.map((i) => i.uid), sample: data.sample || row.items[0].sample, owner: data.owner || null,
      what: row.back ? `${data.what}, and backwards again` : data.what, seconds: row.items.reduce((sum, i) => sum + (i.seconds || 0), 0), index: i };
  });
}

// What waits, with the way to reorder or remove it: buttons, Alt+arrows on a row, or dragging. The server checks that the
// queue is still the one shown, and refuses if it is not.
export default function QueueTable({ state, request }) {
  const [busy, setBusy] = useState(false), [notice, setNotice] = useState(''), [drag, setDrag] = useState(null), [over, setOver] = useState(null);
  const items = state.queue || [], rows = groupRows(items), whole = !state.count || state.count <= items.length;
  const editable = state.queue_enabled && whole && !state.errors?.queue && !busy;
  async function send(body, done) {
    setBusy(true);
    setNotice('');
    try {
      await request('queue-edit', undefined, 'POST', { expected: state.queue_revision, ...body });
      setNotice(done);
    } catch (err) {
      setNotice(err.message);
    } finally {
      setBusy(false);
    }
  }
  const same = (a, b) => a?.data && b?.data && a.block === b.block;
  function move(row, to) {
    const other = rows[to];
    if (!same(row, other) || row === other) return;
    send({ action: 'move', uids: row.uids, ...(to < row.index ? { before: other.uids[0] } : { after: other.uids.at(-1) }) }, `Moved ${row.sample || row.what}.`);
  }
  function remove(row) {
    if (askOthers([row], `Take “${[row.sample, row.what].filter(Boolean).join(': ')}” out of the queue?`, (r) => r.owner) && window.confirm(`Take “${[row.sample, row.what].filter(Boolean).join(': ')}” out of the queue? It will not run.`)) send({ action: 'remove', uids: row.uids }, 'Removed.');
  }
  function clear() {
    if (askOthers(items, 'Take everything that waits out of the queue?', (i) => i.owner) && window.confirm(`Take everything that waits out of the queue (${rows.length} ${rows.length === 1 ? 'step' : 'steps'})? What runs now goes on.`)) send({ action: 'remove', uids: items.map((i) => i.uid) }, 'The queue is empty.');
  }
  const total = rows.reduce((sum, r) => sum + r.seconds, 0);
  if (!rows.length) return <section aria-label="Waiting"><h2>Waiting</h2><p>Nothing is waiting.</p></section>;
  return <section aria-label="Waiting" className="queue-table">
    <h2>Waiting <small>{state.scans > 0 && `${state.scans} ${state.scans === 1 ? 'scan' : 'scans'}, `}{rows.length} {rows.length === 1 ? 'step' : 'steps'}{total > 0 && `, at least ${duration(total)}`}</small>
      {rows.length > 1 && <button className="risky" disabled={!editable} onClick={clear}>Remove all…</button>}</h2>
    {!whole && <p>The queue is long, so it cannot be reordered here.</p>}
    <table>
      <thead><tr><th /><th>Sample</th><th>What</th><th>At least</th><th>Order</th><th /></tr></thead>
      <tbody>{rows.map((row) => <tr key={row.key} draggable={editable && row.data} tabIndex={row.data ? 0 : undefined} title={state.staff ? row.uids.join(' ') : undefined}
        className={`${over === row.key && same(rows[drag], row) ? 'over' : ''} ${row.data ? '' : 'plain'}`}
        onDragStart={(e) => { e.dataTransfer?.setData('text/plain', row.key); setDrag(row.index); }} onDragEnd={() => { setDrag(null); setOver(null); }}
        onDragOver={(e) => { if (drag !== null && same(rows[drag], row)) { e.preventDefault(); setOver(row.key); } }}
        onDrop={(e) => { e.preventDefault(); setOver(null); move(rows[drag], row.index); setDrag(null); }}
        onKeyDown={(e) => { if (e.altKey && editable && row.data && (e.key === 'ArrowUp' || e.key === 'ArrowDown')) { e.preventDefault(); move(row, row.index + (e.key === 'ArrowUp' ? -1 : 1)); } }}>
        <td className="grip" aria-hidden="true">{row.data ? '⠿' : ''}</td>
        <td>{row.sample || '—'}{row.owner && <small className="owner-tag"> {row.owner}</small>}</td>
        <td>{row.what}</td>
        <td>{row.seconds > 0 ? duration(row.seconds) : ''}</td>
        <td>{row.data && <>
          <button aria-label={`Move ${row.sample || row.what} up`} disabled={!editable || !same(row, rows[row.index - 1])} onClick={() => move(row, row.index - 1)}>↑</button>
          <button aria-label={`Move ${row.sample || row.what} down`} disabled={!editable || !same(row, rows[row.index + 1])} onClick={() => move(row, row.index + 1)}>↓</button></>}</td>
        <td><button className="quiet" aria-label={`Remove ${row.sample || row.what}`} title="Take it out of the queue" disabled={!editable} onClick={() => remove(row)}>Remove</button></td>
      </tr>)}</tbody>
    </table>
    <small>Drag a row, or use the arrows or Alt+↑ and Alt+↓ on a row. Steps that take no images stay where they are.</small>
    {notice && <p role="status">{notice}</p>}
  </section>;
}
