import React from 'react';
import { duration } from './QueueBar';
import { some } from './useMany';

export const clock = (seconds) => new Date(Date.now() + seconds * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });

// What a night costs, in the parts one can do something about: exchanges, alignment, exposure. The end is the earliest, since moves and readout are not counted.
export default function NightPlan({ plan, waiting = 0, names, wish, setWish, important }) {
  const night = plan.night;
    if (!night) return null;
  const expose = Math.max(0, plan.seconds - night.exchange_seconds - night.align_seconds);
  const order = night.ids.map((id, i) => ({ id, name: names[id] || night.bars[i] }));
  function move(i, by) {
    const next = order.map((b) => b.id);
    [next[i], next[i + by]] = [next[i + by], next[i]];
    setWish({ ...wish, order: next });
  }
  const extra = night.exchanges - night.fewest;
  const each = night.exchanges ? night.exchange_seconds / night.exchanges : 0;
  const parts = [night.exchanges > 0 && (each ? `${some(night.exchanges, 'exchange')} × ${duration(each)} = ${duration(night.exchange_seconds)}` : `${some(night.exchanges, 'bar change')} by hand, not counted`),
    night.align_seconds > 0 && `alignment ${duration(night.align_seconds)}`, `exposure and waits ${duration(expose)}`].filter(Boolean);
  return <div className="night-plan" aria-label="The plan of the night">
    <p>{parts.join(' · ')}{waiting > 0 && `; with what waits already at least ${duration(plan.seconds + waiting)}`}. Ends about <b>{clock(plan.seconds + waiting)}</b> at the earliest.</p>
    {night.stops > 0 && <p>It waits {night.stops} times at the first film of a bar for Go{night.by_itself ? `, and goes on by itself after ${night.by_itself} min if nobody answers` : ', for as long as it takes'}.</p>}
    {night.exchanges > 0 && <p className={extra > 0 ? 'costly' : ''}>{extra > 0 ? `${some(night.exchanges, 'exchange')}, ${extra} more than the fewest (${night.fewest}), because of the order you asked for.` : `${some(night.exchanges, 'exchange')}: the fewest, each bar once, the one on the stage first.`}</p>}
    {night.bars.length > 1 && <details className="more" open={Boolean(wish.open)} onToggle={(e) => setWish({ ...wish, open: e.currentTarget.open })}><summary>Order of the bars{wish.order.length || wish.important ? ' (as you asked)' : ''}</summary>
      <ol className="night-bars">{order.map((b, i) => <li key={b.id}>{b.name}
        <button type="button" aria-label={`${b.name} earlier`} disabled={!i} onClick={() => move(i, -1)}>↑</button>
        <button type="button" aria-label={`${b.name} later`} disabled={i === order.length - 1} onClick={() => move(i, 1)}>↓</button></li>)}</ol>
      <label className="check"><input type="checkbox" checked={wish.important > 0} onChange={(e) => setWish({ ...wish, important: e.target.checked ? Math.min(10, important) : 0 })} /> Measure the first
        <input type="number" min="1" max={important} aria-label="How many samples go first" disabled={!wish.important} value={wish.important || ''} onChange={(e) => setWish({ ...wish, important: Math.max(1, Math.min(important, +e.target.value || 1)) })} />
        of the samples chosen first, on whatever bar they are</label>
      {(wish.order.length > 0 || wish.important > 0) && <button type="button" onClick={() => setWish({ order: [], important: 0, open: true })}>Back to the fewest exchanges</button>}
    </details>}
  </div>;
}
