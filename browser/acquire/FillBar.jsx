import React, { useEffect, useState } from 'react';
import { hasPosition, version } from './sampleData';

const AXIS = { piezo_x: 'Fine stage X', piezo_y: 'Fine stage Y', piezo_z: 'Fine stage Z', stage_x: 'Coarse stage X', stage_y: 'Coarse stage Y', stage_z: 'Coarse stage Z' };
const round = (v) => String(Math.round(v * 1000) / 1000);

// Positions for the rest of the bar from the two placed samples farthest apart: the same spacing, or the slot number of the spreadsheet.
// `beside` the picture only the button shows, and its panel floats, so that the picture stays still.
export function FillBar({ fill, edit, holder, beside }) {
  const [plan, setPlan] = useState(null), [open, setOpen] = useState(false);
  const { ready, plate, slot, spacing, columns, busy, notice, flagged } = fill;
  const key = JSON.stringify([open, slot, spacing, fill.list.length, fill.list.filter(hasPosition).length]);
  useEffect(() => {
    if (!open || !ready) return undefined;
    let current = true;
    const timer = setTimeout(async () => {
      try {
        const reply = await fill.call({});
        if (current) setPlan(reply);
      } catch (err) {
        if (current) setPlan({ problem: err.message });
      }
    }, 250);
    return () => { current = false; clearTimeout(timer); };
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!open) return undefined;
    const close = (e) => e.key === 'Escape' && setOpen(false);
    window.addEventListener('keydown', close);
    return () => window.removeEventListener('keydown', close);
  }, [open]);
  const fits = plan?.rows?.filter((r) => r.ok) || [], beyond = plan?.rows?.filter((r) => !r.ok) || [];
  async function place() {
    const reply = await fill.run(() => fill.call({ submit: true }));
    if (reply) setOpen(false);
  }
  const confirmAll = () => window.confirm(`Mark ${flagged.length} positions as seen? Do this only after you looked at every one of them on the camera.`)
    && fill.run(() => edit({ op: 'confirm', samples: flagged.map(version) }));
  // Beside the picture it keeps its place, so that a click meant for its neighbour does not open it.
  if (beside && !ready) return <section className="fill-bar beside"><button disabled title="Place two samples first">All others by spacing…</button></section>;
  if (!ready && !flagged.length && !notice) return null;
  const waiting = fill.list.length - fill.list.filter(hasPosition).length;
  return <section className={`fill-bar ${beside ? 'beside' : ''}`} aria-label="Fill the bar">
    {ready && <>
      <button className={beside ? 'primary' : ''} aria-expanded={open} onClick={() => setOpen(!open)} title="Works out the positions of the samples that have none, from two that are placed">
        {beside ? `All ${waiting > 0 ? waiting : 'others'} by spacing…` : `Place the rest of ${holder || 'the bar'}…`}</button>
      {open && <div className="fill-plan">
        <button type="button" className="close" aria-label="Close" onClick={() => setOpen(false)}>×</button>
        <b>{plan?.pitch ? 'The wells of the plate' : 'Distance from one sample to the next'}</b>
        {(columns.length > 0 || plate.length > 0) && <label>Positions from <select aria-label="Where on the bar a sample sits" value={slot === null ? 'order' : `c:${slot}`} onChange={(e) => fill.setSlot(e.target.value === 'order' ? undefined : e.target.value.slice(2))}>
          <option value="order">the order on the holder</option>{plate.map((c) => <option key={`p${c}`} value={`c:${c}`}>{c ? `wells of a plate in “${c}”` : 'the names, as wells of a plate (A1, B2 …)'}</option>)}
          {columns.filter((c) => !plate.includes(c)).map((c) => <option key={c} value={`c:${c}`}>{c}</option>)}</select></label>}
        {plan?.problem && <small role="alert">{plan.problem}</small>}
        {plan?.step && <>
          {plan.pitch ? <small>Worked out from {plan.placed} placed wells. {Object.entries(plan.pitch).map(([k, [col, row]]) => `${AXIS[k]}: ${col} ${plan.units[k]} from column to column, ${row} from row to row`).join('. ')}.
            {plan.placed > 3 ? ` They fit one plate within ${plan.miss} µm.` : ' Place a fourth corner to see how well they fit.'}
            {plan.miss > 100 && <b role="alert"> That is a lot: look again at the placed wells.</b>}</small> : <>
          <div className="sizes">{Object.keys(plan.step).map((k) => <label key={k}>{AXIS[k]}
            <input type="number" step="any" aria-label={`Spacing in ${AXIS[k]} (${plan.units[k]})`} value={spacing[k] ?? round(plan.step[k])}
              onChange={(e) => fill.setSpacing({ ...spacing, [k]: e.target.value })} /> {plan.units[k]}</label>)}</div>
          <small>Best with the first and the last sample of the bar placed, because a small error grows with the distance. {slot ? `Each sample goes to its number in “${slot}” times this spacing.` : 'Spacing from one sample to the next.'}
            {Object.keys(spacing).length > 0 && <> <button type="button" onClick={() => fill.setSpacing({})}>Use the measured spacing</button></>}</small></>}
          <ol className="fill-rows">{fits.slice(0, 3).map((r) => <li key={r.id}>{r.name}: {Object.keys(plan.step).map((k) => `${round(r.pose[k])} ${plan.units[k]}`).join(', ')}</li>)}
            {fits.length > 3 && <li>… and {fits.length - 3} more</li>}</ol>
          {beyond.length > 0 && <p role="alert" className="beyond">{beyond.length === 1 ? `${beyond[0].name} is` : `${beyond.length} samples (${beyond.slice(0, 4).map((r) => r.name).join(', ')}${beyond.length > 4 ? '…' : ''}) are`} outside
            what the stage can reach and will not be placed. {beyond[0].why}.</p>}
          {!plan.limits_known && <small>Finch could not read how far the stages can move, so check the last positions on the camera. A move beyond the limits is refused before it starts.</small>}
          {notice && <small role="alert">{notice}</small>}
          <button className="primary" disabled={busy || !fits.length} onClick={place}>Place {fits.length} {fits.length === 1 ? 'sample' : 'samples'}, to be confirmed</button>
        </>}
      </div>}
    </>}
    {!beside && flagged.length > 0 && <div className="actions">
      <small>◐ {flagged.length} {flagged.length === 1 ? 'position is' : 'positions are'} worked out and not looked at yet.</small>
      <button disabled={busy} onClick={confirmAll}>I looked at all {flagged.length}…</button>
    </div>}
    {notice && <small role="status">{notice}</small>}
  </section>;
}

// The stage steps by the spacing, so that the next sample is in the beam; then it is placed with Shift+click, or confirmed.
export function NextSample({ fill }) {
  if (!fill?.ready) return null;
  return <button title="Moves the stage by the spacing of the samples placed last, so that the next one is in the beam. Then Shift+click it to place it."
    onClick={fill.next}>Step to it</button>;
}
