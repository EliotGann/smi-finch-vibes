import React from 'react';
import { FillBar, NextSample } from './FillBar';

// Says what a click or Shift+click will do now, next to the image where the user is looking.
// Its height never changes, so the image stays still under the pointer.
export default function PlacingBar({ placing, holder, direct }) {
  const click = direct ? 'Click' : 'Shift+click';
  const { moved, target, list, left, skipped, back, skip, stop, resume, problem } = placing;
  return <div className="placing-bar" role="group" aria-label="Place samples">
    {target ? <>
      <button onClick={back} disabled={!back}>◀ Back</button>
      <strong title={target.name}>{click} <em>{target.name}</em></strong>
      <button onClick={skip}>Skip ▶</button>
      <NextSample fill={placing.fill} />
      <FillBar fill={placing.fill} edit={placing.edit} holder={holder} beside />
      {!placing.fill?.ready && <span>{list.length - left} of {list.length} placed</span>}
      <button onClick={stop} title="Clicks then add new samples instead of placing the listed ones">New one instead</button>
    </> : <>
      <span>{holder ? <>{click} adds a sample to <b>{holder}</b>.</> : `${click} adds a sample.`}</span>
      {left > 0 && <button onClick={resume}>Place {left === skipped ? `the ${left} skipped` : `${left} waiting`}</button>}
    </>}
    {placing.fill?.notice && <span role="alert" title={placing.fill.notice}>{placing.fill.notice}</span>}
    {problem && <span role="alert" title={problem}>{problem}</span>}
    {moved && <div className="bar-shift" role="status"><span><b>{moved.name}</b> is now {Object.entries(moved.by).map(([k, v]) => `${v > 0 ? '+' : ''}${k.startsWith('piezo') ? `${v.toFixed(0)} µm` : `${v.toFixed(3)} mm`} in ${k.slice(6).toUpperCase()}${k.startsWith('stage') ? ' (coarse)' : ''}`).join(', ')} from where it was. Was the whole bar moved?</span>
      <button className="primary" onClick={placing.shiftOthers}>Shift the other {moved.count} by the same</button><button onClick={placing.forget}>No, only this one</button></div>}
  </div>;
}
