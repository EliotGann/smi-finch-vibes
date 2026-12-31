import React, { useState } from 'react';
import { duration } from './QueueBar';
import { some } from './useMany';
import { askOthers } from './owner';

// The bars that wait, as blocks: "these bars next" without removing and adding by hand. A bar moves with all its steps;
// what runs or is done stays, and the bar on the stage goes first because it needs no exchange.
export default function QueueBars({ state, request }) {
  const [busy, setBusy] = useState(false), [notice, setNotice] = useState('');
  const blocks = state.blocks || [], movable = blocks.filter((b) => b.holder_id && b.uids.length);
  if (movable.length < 2) return null;
  const editable = state.queue_enabled && !state.errors?.queue && !busy;
  async function send(block, place, done) {
    if (!askOthers(block.owners || [], `${block.name} would be moved in the queue.`, (o) => o)) return;
    setBusy(true);
    setNotice('');
    try {
      await request('queue-edit', undefined, 'POST', { action: 'move', uids: block.uids, expected: state.queue_revision, ...place });
      setNotice(done);
    } catch (err) {
      setNotice(err.message);
    } finally {
      setBusy(false);
    }
  }
  const at = (b) => movable.indexOf(b);
  async function now(b) {
    if (!askOthers(b.owners || [], `${b.name} would go before the bar that runs.`, (o) => o) || !window.confirm(`Finish the film that runs, then ${b.name}?\n\nWhat is left of the bar that is on the stage waits, and Finch brings that bar back afterwards. Two exchanges more.`)) return;
    setBusy(true);
    setNotice('');
    try {
      const reply = await (await request('night-check', undefined, 'POST', { action: 'bar_now', expected: state.queue_revision, uids: b.uids })).json();
      setNotice(`${b.name} goes after this film. ${reply.message}`);
    } catch (err) {
      setNotice(err.message);
    } finally {
      setBusy(false);
    }
  }
  const first = movable[0];
  return <section aria-label="Bars waiting" className="queue-table queue-bars">
    <h2>Bars waiting <small>{some(movable.length, 'bar')} brought by the exchanger</small></h2>
    <table>
      <thead><tr><th>Bar</th>{movable.some((b) => b.owners?.length) && <th>Whose</th>}<th>Scans</th><th>At least</th><th>Order</th></tr></thead>
      <tbody>{movable.map((b, i) => <tr key={b.uids[0]}>
        <td>{i + 1}. {b.name}</td>{movable.some((x) => x.owners?.length) && <td>{b.owners?.join(', ')}</td>}<td>{b.scans}</td><td>{b.seconds > 0 ? duration(b.seconds) : ''}</td>
        <td>
          <button disabled={!editable || b === first} title={b === first ? 'It is next already' : `Measure ${b.name} after the bar that runs, before the other bars`} onClick={() => send(b, { before: first.uids[0] }, `${b.name} is next.`)}>Next</button>
          {state.blocks?.[0]?.uids?.length > 0 && !state.blocks[0].holder_id && <button disabled={!editable} title={`Finish the film that runs, then measure ${b.name}. What is left of the bar that runs waits behind it, and that bar is brought back for it`} onClick={() => now(b)}>After this film</button>}
          <button aria-label={`Move ${b.name} up`} disabled={!editable || !at(b)} onClick={() => send(b, { before: movable[at(b) - 1].uids[0] }, `Moved ${b.name} up.`)}>↑</button>
          <button aria-label={`Move ${b.name} down`} disabled={!editable || at(b) === movable.length - 1} onClick={() => send(b, { after: movable[at(b) + 1].uids.at(-1) }, `Moved ${b.name} down.`)}>↓</button>
        </td></tr>)}</tbody>
    </table>
    <small>A bar moves with all its steps. What runs now or is done stays. The bar that is on the stage goes first, because it needs no exchange.</small>
    {notice && <p role="status">{notice}</p>}
  </section>;
}
