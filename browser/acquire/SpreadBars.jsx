import React, { useEffect, useState } from 'react';
import { usePoll } from './app';
import { usePersisted } from './usePersisted';
import LoadingSheet, { SaveCsv } from './LoadingSheet';
import { some } from './useMany';
import { version } from './sampleData';

const AXES = [['stage_x', 'Coarse stage X (mm)'], ['stage_y', 'Coarse stage Y (mm)'], ['piezo_x', 'Fine stage X (µm)'], ['piezo_y', 'Fine stage Y (µm)']];
const ORDERS = [['list', 'As in the list'], ['name', 'By name'], ['column', 'By a column'], ['chosen', 'The chosen ones first']];
const FIRST = { pitch: '10', axis: 'stage_x', perBar: '', prefix: 'Bar', blank: false, blankAt: 'first', blankName: 'Blank', first: '', direction: 'auto' };

export function sentence(plan, n, view, first) {
  if (!plan) return '';
  const bars = plan.bars.length, hold = plan.places.free;
  const fit = plan.capacity == null ? `${some(plan.per_bar, 'sample')} go on one bar` : `${some(plan.per_bar, 'sample')} of ${plan.pitch} ${plan.unit} fit on one bar`;
  const travel = plan.travel ? ` (the stage travels from ${plan.travel[0]} to ${plan.travel[1]} ${plan.unit}${first === '' || first == null ? ', counted from one end' : ''})` : '';
  const exchanger = view?.configured ? `, the exchanger holds ${hold === 8 ? 8 : `${hold} more`}` : '';
  return `${fit}${travel}; ${some(n, 'sample')} need ${some(bars, 'bar')}${exchanger}.`;
}

// A list of samples without a bar, spread over bars: how many fit is told before anything is done.
export default function SpreadBars({ samples, chosen, columns, many, close, done, sheetName }) {
  const [set, setSet] = usePersisted('smi.spread', FIRST);
  const [order, setOrder] = useState('list'), [start, setStart] = useState('unknown'), [column, setColumn] = useState(''), [only, setOnly] = useState(false), [put, setPut] = useState(true);
  const [plan, setPlan] = useState(null), [problem, setProblem] = useState(''), [busy, setBusy] = useState(false), [made, setMade] = useState(null), [sheet, setSheet] = useState(false);
  const [view] = usePoll('exchanger-state', 10000);
  const loose = samples.filter((s) => !s.holder_id), picked = chosen.filter((s) => !s.holder_id);
  const source = only && picked.length ? picked : loose, hasExchanger = Boolean(view?.configured);
  const change = (next) => setSet({ ...FIRST, ...set, ...next });
  const v = { ...FIRST, ...set };
  const body = () => ({
    op: 'spread', samples: source.map(version), by: order === 'chosen' ? 'list' : order, ...(order === 'column' && column ? { column } : {}), first_ids: order === 'chosen' ? picked.map((s) => s.id) : [],
    pitch: +v.pitch, axis: v.axis, per_bar: v.perBar ? +v.perBar : null, prefix: v.prefix.trim() || 'Bar', reserve: v.blank ? v.blankAt : 'none', blank: v.blankName.trim() || 'Blank',
    first: start === 'at' && v.first !== '' ? +v.first : null, ...(start === 'now' ? { first_now: true } : {}), direction: v.direction, places: put && hasExchanger });
  const key = JSON.stringify([body(), loose.length]);
  useEffect(() => {
    if (made || !source.length || !(+v.pitch > 0)) {
      setPlan(null);
      setProblem(source.length && !made ? 'Enter the distance from one sample to the next.' : '');
      return undefined;
    }
    let current = true;
    const timer = setTimeout(async () => {
      try {
        const reply = await many(body());
        if (current) {
          setPlan(reply);
          setProblem(reply.problems?.[0] || '');
        }
      } catch (err) {
        if (current) {
          setPlan(null);
          setProblem(err.message);
        }
      }
    }, 300);
    return () => { current = false; clearTimeout(timer); };
  }, [key, made]); // eslint-disable-line react-hooks/exhaustive-deps
  async function make() {
    setBusy(true);
    try {
      const reply = await many({ ...body(), dry_run: false });
      setMade(reply);
    } catch (err) {
      setProblem(err.message);
    } finally {
      setBusy(false);
    }
  }
  const shown = made || plan, bars = shown?.bars || [];
  const slots = Math.max(0, ...bars.map((b) => b.slots.length));
  const why = !source.length ? 'Every sample is on a bar already.' : order === 'column' && !column ? 'Choose the column to order by.' : problem || (!plan ? 'Working it out…' : '');
  return <section className="spread-bars" aria-label="Spread over bars">
    <div className="actions"><b>{made ? 'Bars made' : `Spread ${some(source.length, 'sample')} over bars`}</b><button onClick={close}>Close</button></div>
    {!made && <>
      <div className="sizes">
        <label>Distance from one sample to the next <input type="number" min="0" step="any" aria-label="Distance from one sample to the next" value={v.pitch} onChange={(e) => change({ pitch: e.target.value })} /> {AXES.find(([a]) => a === v.axis)[1].match(/\((.*)\)/)[1]}</label>
        <label>Order <select aria-label="Order of the samples" value={order} onChange={(e) => setOrder(e.target.value)}>
          {ORDERS.map(([k, t]) => <option key={k} value={k} disabled={k === 'chosen' && !picked.length} title={k === 'chosen' && !picked.length ? 'Choose samples in the list first' : undefined}>{k === 'chosen' ? `${t}${picked.length ? ` (${picked.length})` : ''}` : t}</option>)}</select></label>
        {order === 'column' && <label>Column <select aria-label="Column to order by" value={column} onChange={(e) => setColumn(e.target.value)}>
          <option value="">Choose…</option>{columns.map((c) => <option key={c}>{c}</option>)}</select></label>}
      </div>
      <div className="sizes">
        <label>The first sample of each bar is <select aria-label="Where the first sample is" value={start} onChange={(e) => setStart(e.target.value)}>
          <option value="unknown">not placed yet: I place it on the camera</option><option value="now">where the stage is now</option><option value="at">at a position I know</option></select></label>
        {start === 'at' && <label>X <input type="number" step="any" aria-label="Position of the first sample" value={v.first} onChange={(e) => change({ first: e.target.value })} /> {plan?.unit || ''}</label>}
        {start === 'now' && plan?.first != null && <small>X = {+plan.first.toFixed(3)} {plan.unit}</small>}
      </div>
      <p role="status" className="spread-fits">{sentence(plan, source.length, view, start === 'unknown' ? null : plan?.first) || (problem ? '' : 'Working it out…')}</p>
      {plan && plan.places.wait.length > 0 && hasExchanger && <small role="status">Bars 1 to {plan.places.fit} go into the places of the exchanger, in this order. {plan.places.wait.length > 2 ? `${plan.places.wait[0]} to ${plan.places.wait.at(-1)}` : plan.places.wait.join(' and ')} wait for the next loading. Put the ones that matter most first: choose them in the list and pick “The chosen ones first”.</small>}
      {problem && <small role="status" className="why">{problem}</small>}
      <details className="more"><summary>Axis, direction, samples per bar, blank, names</summary>
        <div className="sizes">
          <label>Along <select aria-label="Axis along the bar" value={v.axis} onChange={(e) => change({ axis: e.target.value })}>{AXES.map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select></label>
          <label>then toward <select aria-label="Direction along the bar" value={v.direction} onChange={(e) => change({ direction: e.target.value })}><option value="auto">the longer way</option><option value="down">lower values</option><option value="up">higher values</option></select></label>
          <label>Samples per bar <input type="number" min="1" step="1" aria-label="Samples per bar" value={v.perBar} placeholder="as many as fit" onChange={(e) => change({ perBar: e.target.value })} /></label>
          <label>Bars are called <input aria-label="Names of the bars" maxLength={60} value={v.prefix} onChange={(e) => change({ prefix: e.target.value })} /> 1, 2 …</label>
        </div>
        <label className="check"><input type="checkbox" checked={v.blank} onChange={(e) => change({ blank: e.target.checked })} /> Keep a slot for a blank or reference on each bar, at the
          <select aria-label="Where the blank goes" disabled={!v.blank} value={v.blankAt} onChange={(e) => change({ blankAt: e.target.value })}><option value="first">start</option><option value="last">end</option></select>
          <input aria-label="Name of the blank" disabled={!v.blank} maxLength={60} value={v.blankName} onChange={(e) => change({ blankName: e.target.value })} /></label>
        {picked.length > 0 && picked.length < loose.length && <label className="check"><input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} /> Only the {picked.length} chosen</label>}
        {hasExchanger && <label className="check"><input type="checkbox" checked={put} onChange={(e) => setPut(e.target.checked)} /> Put the first bars into the free places of the exchanger</label>}
        <small>{start === 'unknown' ? 'Without a first position no positions are worked out. For each bar you place the first and the last sample on the camera, and Finch does the rest by spacing.' : 'Positions are worked out from the first sample and the distance, and nobody has looked at them yet.'}</small>
      </details>
    </>}
    {made && <p role="status"><b>Made {some(made.made, 'bar')} for {some(made.count, 'sample')}.</b> {made.positions > 0 ? 'Their positions are worked out and nobody has looked at them: go through them on the camera.' : 'No positions yet: put each bar on the stage, place its first and its last sample on the camera, and press “All others by spacing”.'}</p>}
    {bars.length > 0 && <div className="sample-table preview spread-preview"><table>
      <thead><tr><th>Slot</th>{bars.map((b) => <th key={b.name}><span>{b.name}</span>{b.place ? `place ${b.place}` : hasExchanger ? 'waits' : ''}</th>)}</tr></thead>
      <tbody>{Array.from({ length: slots }, (_, i) => <tr key={i}><td>{i + 1}</td>{bars.map((b) => <td key={b.name} className={b.slots[i]?.blank ? 'blank' : ''}>{b.slots[i]?.name}</td>)}</tr>)}</tbody>
    </table></div>}
    <div className="actions">
      {!made && <button className="primary" disabled={busy || Boolean(why) || !bars.length} onClick={make}>{busy ? 'Making…' : `Make ${some(bars.length, 'bar')}`}</button>}
      {bars.length > 0 && <><button onClick={() => setSheet(true)}>Loading sheet…</button><SaveCsv bars={bars} name={sheetName} /></>}
      {!made && why && <small role="status" className="why">{why}</small>}
    </div>
    {sheet && <LoadingSheet bars={bars} close={() => setSheet(false)} />}
  </section>;
}
