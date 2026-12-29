import React from 'react';

// Says what a Shift+click will do now, next to the image where the user is looking.
// Its height never changes, so the image stays still under the pointer.
export default function PlacingBar({ placing, holder, off }) {
  const { target, list, left, skipped, back, skip, stop, resume, problem } = placing;
  if (off) return <div className="placing-bar" />;
  return <div className="placing-bar" role="group" aria-label="Place samples">
    {target ? <>
      <button onClick={back} disabled={!back}>◀ Back</button>
      <strong title={target.name}>Shift+click <em>{target.name}</em></strong>
      <button onClick={skip}>Skip ▶</button>
      <span>{list.length - left} of {list.length} placed</span>
      <button onClick={stop}>Stop</button>
    </> : <>
      <span>{holder ? <>Shift+click adds a sample to <b>{holder}</b>.</> : 'Shift+click adds a sample.'}</span>
      {left > 0 && <button onClick={resume}>Place {left === skipped ? `the ${left} skipped` : `${left} waiting`}</button>}
    </>}
    {problem && <span role="alert" title={problem}>{problem}</span>}
  </div>;
}
