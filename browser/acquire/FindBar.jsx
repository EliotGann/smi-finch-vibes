import React from 'react';
import { HelpLink } from '../help/topic';

const STEPS = [['first', 'One end'], ['second', 'Other end'], ['review', 'Look and fill in']];
const sign = (v, digits = 1) => `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(digits)}`;

// The bar as the on-axis camera shows it: upright, its top edge up. The corners to click are the two on the top edge.
function CameraGuide({ step }) {
  return <svg className="camera-guide" viewBox="0 0 300 70" role="img" aria-label="The mounted bar as the camera sees it, with the two top corners marked">
    <rect x="30" y="18" width="240" height="38" rx="2" className="bar" />
    {[62, 105, 148, 191, 234].map((x) => <rect key={x} x={x - 14} y="26" width="26" height="22" className="film" />)}
    <rect x="30" y="8" width="46" height="34" className="view" />
    <text x="150" y="12" className="up">top edge</text>
    <g className={`pt ${step === 'first' ? 'now' : ''}`}><circle cx="30" cy="18" r="5" /></g>
    <g className={`pt ${step === 'second' ? 'now' : ''}`}><circle cx="270" cy="18" r="5" /></g>
    <text x="30" y="68" className="small">one end</text><text x="232" y="68" className="small">other end</text>
  </svg>;
}

// A short guided sequence beside the camera: the top corners at the two ends, a look at three films, then the places are filled in.
export default function FindBar({ find, blocker }) {
  const { info, open, why, step, now, holder, kept, busy, replace, setReplace } = find;
  const { plan } = now, marks = info?.marks;
  const rows = plan?.rows || [], by = new Map(rows.map((r) => [r.id, r]));
  const fits = rows.filter((r) => r.ok && (replace || !kept.some((k) => k.id === r.id)));
  // Without a photo the way in is Samples, Samples from a photo. Without a known bar on the stage the button stays, and says what to press.
  if ((!holder && !find.bars) || (holder && !info?.has)) { if (!open && !now.done) return null; }
  if (!open) {
    return <section className="find-bar closed" aria-label="Find this bar on the camera">
      <button disabled={Boolean(why) || !find.camera} onClick={find.start} title="Two clicks at the corners of the bar on the camera, a look at three films, and the samples marked on its photo get their positions">Find this bar on the camera…</button>
      {why ? <small>{why}</small> : now.done ? <small role="status">{now.done} Check them next: the line above goes through them one by one.</small>
        : <small>Two clicks at the ends of {holder.name} place the {marks?.samples?.filter((s) => s.name).length} samples marked on its photo.</small>}
    </section>;
  }
  const go = (which, text, side) => <button disabled={Boolean(blocker) || (which === 'first' && !info?.found)} onClick={() => find.near(which, side)}
    title={which === 'first' && !info?.found ? 'Finch has not found this bar before' : ''}>{text}</button>;
  const name = (id) => by.get(id)?.name;
  const card = (id) => {
    const r = by.get(id), mine = now.looked[id];
    if (now.clicking === id) return <div className="find-ask" role="group" aria-label={`Where is ${r.name}`}><span>Click the middle of <b>{r.name}</b> in the camera picture.</span><button onClick={() => find.forget(id)}>Cancel</button></div>;
    if (now.going !== id) return null;
    return <div className="find-ask" role="group" aria-label={`Is ${r.name} under the mark`}>
      <span>Is <b>{r.name}</b> under the mark?</span>
      <button className="primary" onClick={() => find.answer(id, 'yes')}>Yes</button>
      <button onClick={() => find.answer(id, 'click')}>No: click where it is</button>
      <label>Another film is here: <select aria-label={`Which film is under the mark instead of ${r.name}`} value="" onChange={(e) => e.target.value !== '' && find.answer(id, 'other', { name: e.target.value === '-' ? '' : e.target.value })}>
        <option value="">Choose…</option>{rows.filter((x) => x.id !== id).map((x) => <option key={x.id} value={x.name}>{x.name}</option>)}<option value="-">None of these</option></select></label>
      {mine && <small>{mine.answer}</small>}
    </div>;
  };
  const state = (id) => {
    const c = plan?.checks?.find((x) => x.id === id);
    return !c ? 'not looked at' : c.answer === 'yes' ? '✓ under the mark' : c.answer === 'click' ? `✓ off by ${c.off} mm` : `✗ ${c.under ? `${c.under} is there` : 'another film'}`;
  };
  return <section className="find-bar open" aria-label="Find this bar on the camera">
    <div className="find-head">
      <b>Find {holder.name} on the camera</b>
      <ol className="find-steps">{STEPS.map(([key, text], i) => <li key={key} aria-current={step === key ? 'step' : undefined} className={STEPS.findIndex(([k]) => k === step) > i ? 'done' : ''}>{i + 1} {text}</li>)}</ol>
      <button onClick={find.close}>Close</button>
    </div>
    <div className="find-body">
      {step === 'first' && <>
        <CameraGuide step="first" />
        <p>Click the <b>top corner</b> of one end of the bar in the camera picture, as the drawing shows: the upper edge, where the bar ends. Either end will do.
          {info?.found ? ' Finch found this bar before, so the stage can go near its left end.' : ' Finch has not found this bar before: bring one end into the picture with the arrows first.'}</p>
        <div className="actions">{go('first', 'Go near the left end')}{!info?.found && <small>No earlier place to go to.</small>}</div>
      </>}
      {step === 'second' && <>
        <CameraGuide step="second" />
        <p>Now the <b>top corner at the other end</b>. The stage goes {marks?.length} mm, the length you gave for this bar: if that is not this bar's length, fix it first.</p>
        <div className="actions">
          {now.near ? now.near.candidates.map((c) => <React.Fragment key={c.side}>{go('other', `The bar goes on to the ${c.side}`, c.side)}</React.Fragment>) : go('other', 'Go near the other end')}
          <button onClick={find.again}>Click the first corner again</button>
        </div>
      </>}
      {step === 'review' && (plan ? <>
        {plan.agree && <ul className="find-agree" aria-label="How well the clicks agree with the photo">
          <li className={Math.abs(plan.agree.difference) <= 0.5 ? 'good' : ''}>The two corners you clicked are {plan.agree.length} mm apart; the length you gave is {plan.agree.typed} mm ({sign(plan.agree.difference)} mm). This checks your clicks, not the photo.</li>
          <li className={Math.abs(plan.agree.tilt) <= 1 ? 'good' : ''}>The bar is tilted by {plan.agree.tilt}° in the plane; the samples follow that line.</li>
          {plan.notes.map((n) => <li key={n}>{n}.</li>)}
        </ul>}
        {plan.problems.map((p) => <p key={p} role="alert" className="refuse">{p}.</p>)}
        {plan.check_ids.length > 0 && <div className="find-looks">
          <b>Look at {plan.check_ids.length === 3 ? 'three films' : 'the films'} far apart: is each under the mark?</b>
          <ol>{plan.check_ids.map((id) => <li key={id}>
            <div className="actions"><span className="find-name">{name(id)}</span><button disabled={Boolean(blocker)} onClick={() => find.look(id)}>Go to {name(id)}</button>
              <small>{state(id)}</small>{plan.checks.some((c) => c.id === id) && <button className="quiet-link" onClick={() => find.forget(id)}>Look again</button>}</div>
            {card(id)}
          </li>)}</ol>
          {plan.summary && plan.fitted && <p role="status" className="find-summary">{plan.summary}. The places are corrected by it.</p>}
          {plan.cause && !plan.problems.some((p) => p.startsWith(plan.cause)) && <p role="status" className="find-cause">{plan.cause}.</p>}
          {plan.suggest_flip && <div className="actions"><button className="primary" onClick={find.turn}>Turn the bar round and look again</button></div>}
        </div>}
        {plan.ok && <p className="find-accuracy">{plan.accuracy.text}</p>}
        {plan.renews?.length > 0 && <small>{plan.renews.length} of these places are from an earlier fill of this bar and are renewed.</small>}
        {plan.leftover?.length > 0 && <div className="actions find-left"><small>{plan.leftover.join(', ')} {plan.leftover.length === 1 ? 'has' : 'have'} a place from an earlier fill that this photo does not give.</small>
          <button onClick={() => find.takeAway(plan.leftover)}>Take {plan.leftover.length === 1 ? 'it' : 'them'} away</button></div>}
        <div className="actions find-fill">
          {kept.length > 0 && <label className="check"><input type="checkbox" checked={replace} onChange={(e) => setReplace(e.target.checked)} /> Also replace {kept.length === 1 ? 'the confirmed position' : `${kept.length} confirmed positions`} of {kept.slice(0, 3).map((r) => r.name).join(', ')}{kept.length > 3 ? '…' : ''}</label>}
          <button className="primary" disabled={!plan.ok || busy || !fits.length} onClick={find.fill}>{plan.ok ? `Fill in the ${fits.length} places` : 'Fill in the places'}</button>
          {!plan.ok ? <small>Not possible yet: see the red line.</small> : !fits.length ? <small>{kept.length ? 'Every place is confirmed already.' : 'No place can be reached by the stages.'}</small>
            : <small>{plan.checked >= 3 ? 'Looked at three films.' : plan.checked ? `Looked at ${plan.checked} of 3 films.` : 'Not checked.'} They stay marked as to be confirmed.{kept.length > 0 && !replace && ` ${kept.length} confirmed ${kept.length === 1 ? 'position stays' : 'positions stay'} as ${kept.length === 1 ? 'it is' : 'they are'}.`}</small>}
          <button onClick={find.again}>Click the corners again</button>
        </div>
        {rows.some((r) => !r.ok) && <small className="refuse">{rows.filter((r) => !r.ok).length} cannot be reached: {rows.filter((r) => !r.ok).map((r) => `${r.name} (${r.why})`).slice(0, 2).join('; ')}.</small>}
      </> : <p>Working it out…</p>)}
      <p className="find-line" role={now.notice ? 'alert' : undefined}>{now.notice ? <span className="refuse">{now.notice}</span> : blocker ? <small>Moves wait: {blocker}</small> : null}</p>
      <details>
        <summary>What is known from where</summary>
        <small><HelpLink id="coarse-stage" title="What the coarse and the fine stage are" />Along the bar (X) comes from the photo and the length, spread between the two corners you clicked, with the coarse stage (the big motors, for long moves) taking the long way and the fine stage (the small precise one) the rest, as in Fill the bar.
          Across the bar (Y) comes from the photo too, measured down from the top edge. The distance along the beam (Z) and the height of each film's surface are not in a photo: Z is where the stage was when you clicked
          (or the height from a click in the top-down picture), and the alignment of each sample finds the rest. Which way round the bar is, is not in the photo either: the films you look at say so.</small>
      </details>
    </div>
  </section>;
}
