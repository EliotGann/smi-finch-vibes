import React, { useState } from 'react';
import { request } from './app';
import LoadingSheet from './LoadingSheet';
import { usePersisted } from './usePersisted';
import { useCheckFirst } from './checkFirst';
import { MARK_SIDE, some, useMany } from './useMany';
import { SLOT } from './spreadNames';

const SEEN = { full: 'something is there', empty: 'looks empty', unknown: 'not known', stage: 'the bar of this place is on the stage' };

export function slotsOf(bar, samples) {
  return samples.filter((s) => s.holder_id === bar.id).map((s, i) => ({ slot: Number(s.md.columns?.[SLOT]) || i + 1, name: s.name, gone: Boolean(s.md.gone) })).sort((a, b) => a.slot - b.slot);
}

// Several bars into places at once, and a list to tick while loading the garage by hand. Finch cannot see which bar is in a place, only whether something is.
export default function BarPlaces({ bookmarks, view }) {
  const many = useMany(request, bookmarks), { samples = [], holders = [] } = bookmarks;
  const bars = holders.filter((h) => h.sample_ids.length);
  const [order, setOrder] = useState([]), [notice, setNotice] = useState(''), [busy, setBusy] = useState(false), [sheet, setSheet] = useState(false);
  const [ticks, setTicks] = usePersisted('smi.garage', {}), [checkFirst, setCheckFirst] = useCheckFirst();
  const byPlace = [...bars].sort((a, b) => (a.place || 99) - (b.place || 99));
  const list = [...order.filter((id) => bars.some((b) => b.id === id)), ...byPlace.map((b) => b.id).filter((id) => !order.includes(id))].map((id) => bars.find((b) => b.id === id));
  const going = list.slice(0, 8), waits = list.slice(8);
  const out = holders.filter((h) => h.place && h.place <= going.length && !going.some((g) => g.id === h.id));
  const same = going.every((b, i) => b.place === i + 1);
  function move(i, by) {
    const next = list.map((b) => b.id);
    [next[i], next[i + by]] = [next[i + by], next[i]];
    setOrder(next);
  }
  async function put() {
    setBusy(true);
    setNotice('');
    try {
      const reply = await many({ op: 'places', bars: going.map((b) => b.id), places: going.map((_, i) => i + 1) });
      setNotice(`${some(reply.placed, 'bar')} in places 1 to ${reply.placed}.${reply.taken_out.length ? ` ${reply.taken_out.join(', ')} ${reply.taken_out.length === 1 ? 'is' : 'are'} not kept in a place now.` : ''}`);
    } catch (err) {
      setNotice(err.message);
    } finally {
      setBusy(false);
    }
  }
  const tick = (key, on) => {
    setTicks({ ...ticks, [key]: on });
    window.dispatchEvent(new Event('smi:garage'));
  };
  const places = Array.from({ length: 8 }, (_, i) => i + 1), kept = Object.fromEntries(holders.filter((h) => h.place).map((h) => [h.place, h]));
  const sheetBars = places.filter((p) => kept[p]?.sample_ids.length).map((p) => ({ name: kept[p].name, place: p, reversed: kept[p].layout?.reversed, slots: slotsOf(kept[p], samples) }));
  return <details className="bar-places"><summary>Several bars into places, and a list for loading by hand</summary>
    <h3>Put these bars into the places</h3>
    <ol className="night-bars">{list.map((b, i) => <li key={b.id}>{b.name} <small>{b.owner ? `${b.owner}, ` : ''}{some(b.sample_ids.length, 'sample')}{b.place ? `, in place ${b.place} now` : ''}</small>
      {i < 8 ? <small> → place {i + 1}</small> : <small> → waits for the next loading</small>}
      <button type="button" aria-label={`${b.name} earlier`} disabled={!i} onClick={() => move(i, -1)}>↑</button>
      <button type="button" aria-label={`${b.name} later`} disabled={i === list.length - 1} onClick={() => move(i, 1)}>↓</button></li>)}</ol>
    {out.length > 0 && <small role="status">{out.map((h) => `${h.name} (place ${h.place})`).join(', ')} will not be kept in a place any more.</small>}
    {waits.length > 0 && <small role="status">The exchanger holds 8: {waits.map((b) => b.name).slice(0, 3).join(', ')}{waits.length > 3 ? ' …' : ''} wait for the next loading. Move the ones that matter up.</small>}
    <div className="actions">
      <button className="primary" disabled={busy || !going.length || same} onClick={put}>Put the first {going.length} into places 1 to {going.length}</button>
      {same && going.length > 0 && <small className="why">They are in these places already.</small>}
      {notice && <small role="status">{notice}</small>}
    </div>
    <h3>Loading by hand</h3>
    <p><small>Finch cannot see which bar is in a place, only whether something is there. Read the name on each bar when you put it in, and put its marked end to the {MARK_SIDE}. The ticks stay in this browser.</small></p>
    <ul className="garage-list">{places.map((p) => {
      const cell = view?.places?.find((c) => c.place === p), bar = kept[p], seen = cell?.on_stage ? 'stage' : cell?.seen, key = bar && `${bar.id}:${p}`, first = bar && slotsOf(bar, samples).find((s) => !s.gone);
      const warning = !bar ? (seen === 'full' ? `Something is in place ${p}, but no bar is kept for it.` : '')
        : ticks[key] && seen === 'empty' ? 'You ticked this, but the exchanger sees the place empty.' : '';
      return <li key={p} className={warning ? 'odd' : ''}>
        {bar ? <label className="check"><input type="checkbox" checked={Boolean(ticks[key])} onChange={(e) => tick(key, e.target.checked)} /> <span>Place {p}: <b>{bar.name}</b>{bar.owner ? ` (${bar.owner})` : ''}, first sample {first?.name || 'none'}, {some(bar.sample_ids.length, 'sample')}, marked end to the {MARK_SIDE}{bar.layout?.reversed ? ', loaded the other way round' : ''}</span></label>
          : <span>Place {p}: no bar kept here.</span>}
        {seen && <small>The exchanger sees: {SEEN[seen]}.</small>}{warning && <small className="why bad" role="status">{warning}</small>}
      </li>;
    })}</ul>
    <div className="actions">
      <button type="button" disabled={!sheetBars.length} title={sheetBars.length ? '' : 'No bar with samples is kept in a place'} onClick={() => setSheet(true)}>Loading sheet…</button>
      <label className="check"><input type="checkbox" checked={checkFirst} onChange={(e) => setCheckFirst(e.target.checked)} /> Before a bar is measured, stop at its first sample, so that I can see on the camera that it is the right bar</label>
    </div>
    {sheet && <LoadingSheet bars={sheetBars} title="Loading sheet: the garage" close={() => setSheet(false)} />}
  </details>;
}
