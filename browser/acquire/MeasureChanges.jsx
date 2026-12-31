import React, { useState } from 'react';
import { CHANGES, apart, imagesOf, numbers, temperatures } from './changes';
import { EDGES, edgeName, energyCount, regionsAt } from './edges';

function Number_({ s, set, k, label, unit = '', ...rest }) {
  return <input type="number" step="any" aria-label={label} value={s[k]} onChange={(e) => set({ [k]: e.target.value })} {...rest} />;
}

function List({ s, set, k, label, unit, read = numbers }) {
  const values = read(s[k]), good = values.length > 0 && values.every(Number.isFinite);
  return <label title="Separate them by commas, or write a range such as 30 to 90 by 10">{label} <input aria-label={label} value={s[k]} onChange={(e) => set({ [k]: e.target.value })} />
    {good && values.length > 4 && <small>{values.length}: {values[0]} … {values.at(-1)}{unit}</small>}</label>;
}

function Regions({ value, change }) {
  const set = (i, key, text) => change({ ...value, rows: value.rows.map((r, j) => (i === j ? { ...r, [key]: text } : r)) });
  return <div className="regions">
    <label>From <input type="number" step="any" aria-label="First energy (eV)" value={value.from} onChange={(e) => change({ ...value, from: e.target.value })} /> eV</label>
    {value.rows.map((r, i) => <div key={i}>
      <label>to <input type="number" step="any" aria-label={`End of region ${i + 1} (eV)`} value={r.to} onChange={(e) => set(i, 'to', e.target.value)} /> eV</label>
      <label>every <input type="number" step="any" min="0" aria-label={`Step in region ${i + 1} (eV)`} value={r.step} onChange={(e) => set(i, 'step', e.target.value)} /> eV</label>
      {value.rows.length > 1 && <button type="button" aria-label={`Remove region ${i + 1}`} onClick={() => change({ ...value, rows: value.rows.filter((_, j) => j !== i) })}>×</button>}
    </div>)}
    {value.rows.length < 10 && <button type="button" onClick={() => change({ ...value, rows: [...value.rows, { to: String(+value.rows.at(-1).to + 50), step: value.rows.at(-1).step }] })}>Add a region</button>}
  </div>;
}

const EDITORS = {
  temperature: ({ s, set, caps }) => <>
    {(caps?.stages?.length > 1 || (caps?.stages?.length && !caps.stages.includes(s.heater))) && <label>Heating stage <select aria-label="Heating stage" value={s.heater} onChange={(e) => set({ heater: e.target.value })}>
      {['linkam', 'lakeshore'].map((k) => <option key={k} value={k} disabled={!caps.stages.includes(k)}>{k === 'linkam' ? 'Linkam' : 'Lakeshore'}{caps.stages.includes(k) ? '' : ' (not connected)'}</option>)}</select></label>}
    <List {...{ s, set }} k="temps" label="Temperatures (°C)" unit=" °C" read={(text) => temperatures(text, s.soak).values} />
    <label>Once it is there within 1 °C, wait <Number_ {...{ s, set }} k="soak" label="Wait at each temperature (s)" min="0" /> s</label>
    <label>Afterwards <select aria-label="The heater afterwards" value={s.heaterOff ? 'off' : 'stay'} onChange={(e) => set({ heaterOff: e.target.value === 'off' })}><option value="off">turn the heater off</option><option value="stay">stay at the last temperature</option></select></label>
    {s.on.includes('positions') && <div className="sizes"><label title="So that no place is hit twice">At every temperature move on by <Number_ {...{ s, set }} k="creepX" label="Move on in X at every temperature (µm)" /> µm in X</label>{!s.on.includes('incidence') && <label>and <Number_ {...{ s, set }} k="creepY" label="Move on in Y at every temperature (µm)" /> µm in Y</label>}</div>}
    <small>All samples are measured at one temperature before the next. Also up and down: 30, 60, 30. A longer wait at one of them, in seconds: 60 (1800). The measured temperature is recorded with every image.</small></>,
  arc: ({ s, set }) => <>
    <List {...{ s, set }} k="arc" label="WAXS angles (°)" unit="°" />
    <label className="choice" title="Fewer moves of the heavy detector arm, but each sample is visited once for every angle"><input type="checkbox" checked={s.arcLast} onChange={(e) => set({ arcLast: e.target.checked })} /> All samples at one angle, then the next angle</label>
    {s.arcLast && s.q === 'both' && <label title="Below about 15° the WAXS detector is in front of the SAXS detector">SAXS only from <Number_ {...{ s, set }} k="saxsFrom" label="SAXS only from (°)" />° on</label>}</>,
  phi: ({ s, set }) => <>
    <div className="sizes"><label>From <Number_ {...{ s, set }} k="phiFrom" label="Rotation from (°)" />°</label><label>to <Number_ {...{ s, set }} k="phiTo" label="Rotation to (°)" />°</label>
      <label>every <Number_ {...{ s, set }} k="phiStep" label="Rotation step (°)" min="0" />°</label></div>
    <label className="choice" title="Comparing the two shows whether the beam changed the sample"><input type="checkbox" checked={s.phiRef} onChange={(e) => set({ phiRef: e.target.checked })} /> A reference image before and after, at <Number_ {...{ s, set }} k="phiZero" label="Reference angle (°)" disabled={!s.phiRef} />°</label>
    <small>These are the angles the stage shows (phi). If your sample faces the beam at another angle than 0°, move the whole range by it.</small></>,
  energy: ({ s, set }) => <>
    <label title="The energy where the element absorbs strongly. The scan runs from a little below to a little above it">Edge <select aria-label="Absorption edge" value={s.edge} onChange={(e) => set({ edge: e.target.value, ...(EDGES[e.target.value] ? { regions: regionsAt(EDGES[e.target.value], s.count) } : {}) })}>
      {Object.keys(EDGES).map((k) => <option key={k} value={k}>{edgeName(k)}</option>)}</select></label>
    <label title="Fewer energies are faster, more show finer features. Steps stay finest at the edge.">Energies <input type="range" min="20" max="300" step="10" aria-label="Number of energies" value={s.count}
      onChange={(e) => set({ count: +e.target.value, regions: regionsAt(EDGES[s.edge], +e.target.value) })} /> {s.regions.rows.every((r) => +r.step > 0) ? energyCount(s.regions) : '—'}</label>
    <Regions value={s.regions} change={(next) => set({ regions: next })} />
    <label title="When the edge is found a few eV beside its book value, move the whole list by the difference">Move all of them by <Number_ {...{ s, set }} k="shift" label="Move all energies by (eV)" /> eV</label>
    <label className="choice"><input type="checkbox" checked={s.back} onChange={(e) => set({ back: e.target.checked })} /> Go back to the present energy at the end</label>
    <label>Direction <select aria-label="Direction of the energy scans" value={s.order} disabled={s.repeat} onChange={(e) => set({ order: e.target.value })}>
      <option value="alternate">up, then down for the next sample (faster)</option><option value="same">always up</option></select></label>
    <label className="choice" title="If the two scans of a sample differ, the beam changed it, or the energy did not come back to the same value."><input type="checkbox" checked={s.repeat} onChange={(e) => set({ repeat: e.target.checked })} /> Repeat each scan backwards, to check for beam damage</label></>,
  incidence: ({ s, set, caps }) => <>
    <List {...{ s, set }} k="incidence" label="Incidence angles (°)" unit="°" />
    <label title="Finds the height of the surface and the angle at which it lies flat in the beam. Incidence angles count from there">Align the surface <select aria-label="Align the surface" value={s.align} onChange={(e) => set({ align: e.target.value })}>
      <option value="once" disabled={!caps?.align}>of every sample first</option><option value="missing" disabled={!caps?.align}>only of samples not aligned yet</option>
      <option value="temperature" disabled={!caps?.align || !s.on.includes('temperature')}>again at every temperature</option><option value="no">no, use the saved angles</option></select></label>
    {!caps?.align && <small>Aligning in the queue needs an update of the beamline software. Ask staff.</small>}
    {s.align !== 'no' && <details><summary>How to align</summary>
      <label>Method <select aria-label="Alignment method" value={s.routine} onChange={(e) => set({ routine: e.target.value })}>
        <option value="alignment_gisaxs">full (about 90 s)</option><option value="quickalign_gisaxs">quick, when it is nearly right already</option>
        <option value="alignement_gisaxs_doblestack">full, for the double-stack holder</option><option value="alignement_gisaxs_hex">full, with the coarse stage</option></select></label>
      <label title="The angle of the reflection used to align, a little above the critical angle">Reflection at <Number_ {...{ s, set }} k="alignAngle" label="Angle for the alignment (°)" min="0.02" max="2" />°</label>
      {caps?.together && <label className="choice" title="Saves moving the beamstop and the attenuators back and forth for every sample. Untick it if the samples drift or dry"><input type="checkbox" checked={s.together} onChange={(e) => set({ together: e.target.checked })} /> Align all samples first, then measure them</label>}
      <label>If a sample cannot be aligned <select aria-label="If a sample cannot be aligned" value={s.goOn ? 'on' : 'stop'} onChange={(e) => set({ goOn: e.target.value === 'on' })}>
        <option value="on">leave it out, mark it, go on</option><option value="stop">stop the queue</option></select></label></details>}</>,
  positions: ({ s, set }) => <>
    <div className="sizes"><label><Number_ {...{ s, set }} k="mapNx" label="Positions in X" min="1" step="1" /> in X over</label><label><Number_ {...{ s, set }} k="mapX" label="Width of the positions (µm)" min="0" /> µm</label></div>
    {!s.on.includes('incidence') && <div className="sizes"><label><Number_ {...{ s, set }} k="mapNy" label="Positions in Y" min="1" step="1" /> in Y over</label><label><Number_ {...{ s, set }} k="mapY" label="Height of the positions (µm)" min="0" /> µm</label></div>}
    <label>The saved position is <select aria-label="The saved position is" value={s.mapStart} onChange={(e) => set({ mapStart: e.target.value })}>
      <option value="middle">the middle</option><option value="up">the first point, then to larger values</option><option value="down">the first point, then to smaller values</option></select></label>
    <small>{step(s)}Columns named length and points in the spreadsheet set the line of each sample.</small></>,
  time: ({ s, set }) => <>
    <div className="sizes"><label><Number_ {...{ s, set }} k="times" label="Images over time" min="2" step="1" /> images,</label><label>one every <Number_ {...{ s, set }} k="every" label="Seconds between images" min="0" /> s</label></div>
    <small>{+s.times > 1 && +s.every > 0 ? `About ${Math.round(s.times * s.every / 6) / 10} min. ` : ''}Every image has its time. You can stop at any moment and keep what was taken.</small></>,
};

function step(s) {
  const one = (n, size) => (+n > 1 && +size > 0 ? +(size / (n - 1)).toFixed(2) : null), x = one(s.mapNx, s.mapX), y = one(s.mapNy, s.mapY);
  return x || y ? `One every ${[x && `${x} µm in X`, y && `${y} µm in Y`].filter(Boolean).join(' and ')}. ` : '';
}

// The area for the new spots, and how far apart that puts them; along a line the distance can be typed instead.
function Spots({ s, set }) {
  const count = (imagesOf(s) || []).reduce((a, b) => a * b, 1), films = s.on.includes('incidence'), high = films ? 0 : +s.spotsY;
  const [typed, setTyped] = useState(null); // while typing, or every digit would be worked out anew
  const gap = apart(count, +s.spotsX, high), line = !(high > 0) && count > 1;
  return <div className="editor">{!s.on.includes('time') && <label title="Such as 3 spots of each sample at every temperature"><Number_ {...{ s, set }} k="spotImages" label="Spots each time" min="1" step="1" /> {+s.spotImages > 1 ? 'spots each time' : 'spot each time'}{s.on.includes('temperature') && ', so at every temperature'}</label>}
    <div className="sizes"><label>within <Number_ {...{ s, set }} k="spotsX" label="Width of the spots (µm)" min="0" /> µm in X</label>
    {!films && <label>and <Number_ {...{ s, set }} k="spotsY" label="Height of the spots (µm)" min="0" /> µm in Y</label>}</div>
    {line ? <label>which is one every <input type="number" min="0" step="any" aria-label="Distance between the spots (µm)" value={typed ?? +gap.toFixed(2)} onBlur={() => setTyped(null)}
      onChange={(e) => { setTyped(e.target.value); if (+e.target.value > 0) set({ spotsX: String(+(e.target.value * (count - 1)).toFixed(1)) }); }} /> µm for {count} images</label>
      : count > 1 && <small>{count} images, {gap.toFixed(1)} µm apart. The beam should be smaller than that.</small>}
    {films && <small>Only along X: for films, Y is the height of the surface.</small>}</div>;
}

// What changes during the measurement: tick, and its settings open below.
export default function MeasureChanges({ s, set, caps, heater, here, fresh }) {
  const toggle = (k) => set({ on: Object.keys(CHANGES).filter((c) => (c === k ? !s.on.includes(k) : s.on.includes(c))) });
  const why = (k) => (k === 'temperature' && !heater ? 'heating stage not connected' : k === 'incidence' && here ? 'needs samples from the list' : '');
  return <div className="changes" role="group" aria-label="What changes">
    <span>What changes, slowest first:</span>
    {Object.keys(CHANGES).map((k) => { const Editor = EDITORS[k], on = s.on.includes(k); return <div key={k} className={on ? 'change on' : 'change'}>
      <label className="choice"><input type="checkbox" checked={on} disabled={!on && Boolean(why(k))} onChange={() => toggle(k)} /> {CHANGES[k]}{why(k) && <small> ({why(k)})</small>}</label>
      {on && <div className="editor"><Editor {...{ s, set, caps }} /></div>}
    </div>; })}
    {!s.on.includes('positions') && <div className={s.spots ? 'change on' : 'change'}>
      <label className="choice" title={fresh ? 'The beam damages many samples. The spots are spread evenly over an area around the sample position.' : ''}>
        <input type="checkbox" checked={s.spots} disabled={!fresh && !s.spots} onChange={(e) => set({ spots: e.target.checked })} /> New spots, never the same place twice</label>
      {!fresh && <small>New spots need an update of the beamline software. Ask staff.</small>}
      {s.spots && <Spots {...{ s, set }} />}
    </div>}
  </div>;
}
