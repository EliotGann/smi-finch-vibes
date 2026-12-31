import React from 'react';
import { FillBar, NextSample } from './FillBar';

// Says what a click or Shift+click will do now, next to the image where the user is looking.
// Its height never changes, so the image stays still under the pointer.
export default function PlacingBar({ placing, holder, direct }) {
  const click = direct ? 'Click' : 'Shift+click';
  const { target, list, left, skipped, back, skip, stop, resume, problem } = placing;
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
  </div>;
}
