import React from 'react';
import { exampleName, NAME_PARTS, USUAL_NAME, numbers, partsFor } from './changes';

// What only some experiments need, and what makes later help harder: kept behind a click of its own.
function OwnName({ s, set, sample }) {
  const parts = s.nameParts, can = partsFor(s);
  const change = (i, more) => set({ nameParts: parts.map((p, j) => (i === j ? { ...p, ...more } : p)) });
  const swap = (i) => set({ nameParts: parts.map((p, j) => (j === i - 1 ? parts[i] : j === i ? parts[i - 1] : p)) });
  return <div className="editor name-builder">
    <p>Name of the first image: <b>{exampleName(s, sample)}</b></p>
    <ol>
      <li><span>sample name</span></li>
      {parts.map((p, i) => { const [text, label, digits] = NAME_PARTS[p.part], there = can.includes(p.part); return <li key={i} className={there ? '' : 'stray'}>
        <button type="button" aria-label={`${text} earlier`} disabled={!i} onClick={() => swap(i)}>↑</button>
        <span>{text}{!there && ' (not in this measurement)'}</span>
        <input aria-label={`Letters for ${text}`} title={p.part === 'text' ? 'The text' : 'Letters in front of the value'} maxLength={20} value={p.label ?? label} onChange={(e) => change(i, { label: e.target.value })} />
        {digits !== null && <select aria-label={`Digits of ${text}`} title="Digits after the point" value={p.digits ?? digits} onChange={(e) => change(i, { digits: +e.target.value })}>{[0, 1, 2, 3, 4].map((n) => <option key={n} value={n}>{n} {n === 1 ? 'digit' : 'digits'}</option>)}</select>}
        <button type="button" aria-label={`Remove ${text}`} onClick={() => set({ nameParts: parts.filter((_, j) => j !== i) })}>×</button></li>; })}
    </ol>
    <div className="sizes"><select aria-label="Add a part to the name" value="" onChange={(e) => set({ nameParts: [...parts, { part: e.target.value }] })}>
      <option value="">Add a part…</option>{can.filter((k) => k === 'text' || !parts.some((p) => p.part === k)).map((k) => <option key={k} value={k}>{NAME_PARTS[k][0]}</option>)}</select>
      <button type="button" onClick={() => set({ nameParts: USUAL_NAME(s) })}>Start from the usual name</button></div>
    <small>Images that the name would not tell apart get a number. All values are recorded with the data in any case. Staff and the Analysis pages know the usual names, so help is harder to give with names of your own.</small>
  </div>;
}

export default function MeasureAdvanced({ s, set, caps, sample }) {
  const has = (k) => s.on.includes(k), angles = [has('arc') && 'arc', has('incidence') && 'incidence'].filter(Boolean);
  const used = [s.eachOf !== 'no' && angles.includes(s.eachOf), s.wait !== 'no', s.ownName].some(Boolean);
  const wanted = s.eachOf === 'no' ? 0 : numbers(s[s.eachOf]).length, given = numbers(s.eachTimes).length;
  return <details className="more"><summary>Advanced: waiting for you, exposure for each angle, file names{used ? ' (in use)' : ''}</summary>
    <label title="For your own equipment: the queue stops there, and a Go button appears at the top of every page">Wait until I press Go <select aria-label="Wait until I press Go" value={s.wait} disabled={!caps.wait && s.wait === 'no'} onChange={(e) => set({ wait: e.target.value })}>
      <option value="no">no</option><option value="start">before the first scan</option><option value="each">before every sample</option></select></label>
    {s.wait !== 'no' && <label>Reminder <input aria-label="What to do before Go" maxLength={200} placeholder="Start the syringe pump" value={s.waitFor} onChange={(e) => set({ waitFor: e.target.value })} /></label>}
    <label title="Such as 0.5 s at small and 5 s at large angles">Another exposure for each <select aria-label="Another exposure for each" value={angles.includes(s.eachOf) ? s.eachOf : 'no'} disabled={!angles.length || (!caps.exposures && s.eachOf === 'no')} onChange={(e) => set({ eachOf: e.target.value })}>
      <option value="no">no, the same for all</option>{has('arc') && <option value="arc">WAXS angle</option>}{has('incidence') && <option value="incidence">incidence angle</option>}</select></label>
    {angles.includes(s.eachOf) && <label>Exposures (s), in the order of the {s.eachOf === 'arc' ? 'WAXS' : 'incidence'} angles {s[s.eachOf]} <input aria-label="Exposures for each angle (s)" value={s.eachTimes} onChange={(e) => set({ eachTimes: e.target.value })} />
      {given !== wanted && <small>{given} of {wanted} given</small>}</label>}
    <label className="choice"><input type="checkbox" checked={s.ownName} disabled={!caps.exposures && !s.ownName} onChange={(e) => { if (!e.target.checked || window.confirm('Build your own file names?\n\nStaff and the Analysis pages know the usual names. With your own it is harder to help you later.')) set({ ownName: e.target.checked, ...(e.target.checked && !s.nameParts.length ? { nameParts: USUAL_NAME(s) } : {}) }); }} /> File names of my own</label>
    {s.ownName && <OwnName {...{ s, set, sample }} />}
    {(!caps.exposures || !caps.wait) && <small>Some of these need an update of the beamline software. Ask staff.</small>}
  </details>;
}
