import React from 'react';

const STEPS = [['a', 'Corner A'], ['b', 'Corner B'], ['review', 'Look and fill in']];
const sign = (v, digits = 1) => `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(digits)}`;

// A short guided sequence beside the camera: two clicks at the corners, how well they agree with the photo, one sample looked at, then the places are filled in.
export default function FindBar({ find, blocker }) {
  const { info, open, why, step, now, holder, kept, busy, replace, setReplace } = find;
  const { plan, looked } = now, marks = info?.marks, edge = marks?.edge === 'bottom' ? 'bottom' : 'top';
  const rows = plan?.rows || [], fits = rows.filter((r) => r.ok && (replace || !kept.some((k) => k.id === r.id))), check = rows.find((r) => r.id === plan?.check);
  if ((!holder || !info?.has) && !open && !now.done) return null; // without a photo the way in is Samples, Samples from a photo
  if (!open) {
    return <section className="find-bar closed" aria-label="Find this bar on the camera">
      <button disabled={Boolean(why) || !find.camera} onClick={find.start} title="Two clicks at the corners of the bar on the camera, and the samples marked on its photo get their positions">Find this bar on the camera…</button>
      {why ? <small>{why}</small> : now.done ? <small role="status">{now.done} Check them next: the line above goes through them one by one.</small>
        : <small>Two clicks at the corners of {holder.name} place the {marks?.samples?.filter((s) => s.name).length} samples marked on its photo.</small>}
    </section>;
  }
  const go = (end) => <button disabled={Boolean(blocker) || (end === 'A' && !info?.found)} onClick={() => find.near(end)}
    title={end === 'A' && !info?.found ? 'Finch has not found this bar before' : ''}>Go near corner {end}</button>;
  return <section className="find-bar open" aria-label="Find this bar on the camera">
    <div className="find-head">
      <b>Find {holder.name} on the camera</b>
      <ol className="find-steps">{STEPS.map(([key, text], i) => <li key={key} aria-current={step === key ? 'step' : undefined} className={STEPS.findIndex(([k]) => k === step) > i ? 'done' : ''}>{i + 1} {text}</li>)}</ol>
      <button onClick={find.close}>Close</button>
    </div>
    <div className="find-body">
      {step === 'a' && <>
        <p>Click <b>corner A</b> in the camera picture: the corner at the outboard end, on the {edge} edge of the bar as it sits on the stage.
          {info?.found ? ' Finch found this bar before, so the stage can go near it.' : ' Finch has not found this bar before: bring the corner into the picture with the arrows first.'}</p>
        <div className="actions">{go('A')}{!info?.found && <small>No earlier place to go to.</small>}</div>
      </>}
      {step === 'b' && <>
        <p>Corner A is clicked. Now click <b>corner B</b>: the other end of the same {edge} edge.</p>
        <div className="actions">
          {now.near ? now.near.candidates.map((c) => <button key={c.side} disabled={Boolean(blocker)} onClick={() => find.near('B', c.side)}>B is to the {c.side} of A</button>) : go('B')}
          <button onClick={find.again}>Click corner A again</button>
        </div>
      </>}
      {step === 'review' && (plan ? <>
        {plan.agree && <ul className="find-agree" aria-label="How well the clicks agree with the photo">
          <li className={Math.abs(plan.agree?.difference) <= 0.5 ? 'good' : ''}>Length: {plan.agree?.length} mm between the corners, {plan.agree?.typed} mm in the photo ({sign(plan.agree?.difference)} mm).</li>
          <li className={Math.abs(plan.agree?.tilt) <= 1 ? 'good' : ''}>The bar is tilted by {plan.agree?.tilt}° in the plane; the samples follow that line.</li>
          {plan.notes.map((n) => <li key={n}>{n}.</li>)}
        </ul>}
        {plan.problems.map((p) => <p key={p} role="alert" className="refuse">{p}.</p>)}
        {plan.ok && check && <div className="actions find-check">
          <span>Look at one sample: <b>{check.name}</b>.</span>
          <button disabled={Boolean(blocker)} onClick={find.check}>Go to {check.name}</button>
          {now.checking && <><small>Click its middle in the picture, or</small><button onClick={() => find.set({ checking: false, looked: { id: check.id, pose: check.pose, said: true } })}>It is in the beam</button></>}
          {looked?.said ? <small role="status">You looked: it is in the beam.</small> : looked && plan.looked && (Math.hypot(plan.looked.dx, plan.looked.dy) < 30 ? <small role="status">Right there (off by {Math.round(Math.hypot(plan.looked.dx, plan.looked.dy))} µm).</small>
            : <><small role="status">It was off by {sign(plan.looked.dx / 1000, 2)} mm in X and {sign(plan.looked.dy / 1000, 2)} mm in Y.</small>
              <button onClick={() => find.set({ shift: plan.looked.shift, looked: null })}>Move all places by that</button></>)}
          {!looked && !now.checking && <small>Not looked at yet.</small>}
        </div>}
        {now.shift && <small>All places moved by {sign(now.shift[0] / 1000, 2)} mm in X and {sign(now.shift[1] / 1000, 2)} mm in Y. <button onClick={() => find.set({ shift: null })}>Undo</button></small>}
        <div className="actions find-fill">
          {kept.length > 0 && <label className="check"><input type="checkbox" checked={replace} onChange={(e) => setReplace(e.target.checked)} /> Also replace {kept.length === 1 ? 'the confirmed position' : `${kept.length} confirmed positions`} of {kept.slice(0, 3).map((r) => r.name).join(', ')}{kept.length > 3 ? '…' : ''}</label>}
          <button className="primary" disabled={!plan.ok || busy || !fits.length} onClick={find.fill}>{plan.ok ? `Fill in the ${fits.length} places` : 'Fill in the places'}</button>
          {!plan.ok ? <small>Not possible yet: see the red line.</small> : !fits.length ? <small>{kept.length ? 'Every place is confirmed already.' : 'No place can be reached by the stages.'}</small>
            : kept.length > 0 && !replace ? <small>{kept.length} confirmed {kept.length === 1 ? 'position stays' : 'positions stay'} as {kept.length === 1 ? 'it is' : 'they are'}.</small> : <small>They stay marked as to be confirmed.</small>}
          <button onClick={find.again}>Click the corners again</button>
        </div>
        {rows.some((r) => !r.ok) && <small className="refuse">{rows.filter((r) => !r.ok).length} cannot be reached: {rows.filter((r) => !r.ok).map((r) => `${r.name} (${r.why})`).slice(0, 2).join('; ')}.</small>}
      </> : <p>Working it out…</p>)}
      <p className="find-line" role={now.notice ? 'alert' : undefined}>{now.notice ? <span className="refuse">{now.notice}</span> : blocker ? <small>Moves wait: {blocker}</small> : null}</p>
      <details>
        <summary>What is known from where</summary>
        <small>Along the bar (X) comes from the photo and the length, spread between the two corners you clicked, with the coarse stage taking the long way and the fine stage the rest, as in Fill the bar.
          Across the bar (Y) comes from the photo too, measured from the {edge} edge. The distance along the beam (Z) and the height of each film's surface are not in a photo: Z is where the stage was when you clicked (or the height from a click in the top-down picture), and the alignment of each sample finds the rest.</small>
      </details>
    </div>
  </section>;
}
