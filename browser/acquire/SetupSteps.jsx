import React, { useEffect, useState } from 'react';
import { Shutter, StartWaxs } from './panels';
import { DANGER, LADDER, isDark, SHOT_LIMIT, WARN, factorName, feedbackWords, level, measuredCentre, mm, ologText, pixels, predict, rate, same, shadowStep, stepLess, undoWhy, when } from './setupLogic';

const STANDARD = ['YAG', 'AgB', 'blank', 'direct beam'];
const Words = ({ children }) => <p className="setup-line">{children}</p>;

function Note({ c, step }) {
  const note = c.outcome(step);
  return note ? <p className={`setup-note ${note.bad ? 'bad' : ''}`} role="status">{note.text}</p> : null;
}

// One line about what the worker does not offer yet, and the buttons of the step greyed out.
const Missing = ({ plans }) => (plans.length ? <p className="setup-why">The worker does not offer {plans.join(', ')} yet.</p> : null);

function Exposure({ c }) {
  return <label className="setup-exposure" title="How long one picture is exposed">Exposure (s)
    <input type="number" min="0.001" max="60" step="any" value={c.exposure} aria-label="Exposure (s)" onChange={(e) => c.setExposure(e.target.value)} />
    {!(Number(c.exposure) > 0) && <small className="setup-why">Enter an exposure above 0 s.</small>}</label>;
}

export function GoTo({ c }) {
  return <span className="setup-goto">Go to {c.places.length ? c.places.map((p) => <button key={p.id} disabled={!c.can('move_stages')} title={`Move both stages to ${p.name}`}
    onClick={() => c.act('places', { action: 'place', op: 'go', id: p.id })}>{p.name}</button>) : 'a place: none saved yet (step 7)'}</span>;
}

function Places({ c }) {
  const [name, setName] = useState('');
  const missing = STANDARD.filter((s) => !c.places.some((p) => p.name.toLowerCase() === s.toLowerCase()));
  const edit = (body) => c.act('places', { action: 'place', ...body });
  return <div className="setup-places">
    {c.places.map((p) => <div className="setup-place" key={p.id}>
      <b>{p.name}</b><small>{when(p.saved)}</small>
      <button disabled={!c.can('move_stages')} onClick={() => edit({ op: 'go', id: p.id })}>Go there</button>
      <button onClick={() => edit({ op: 'save', id: p.id })} title="Replace this place by where both stages are now">Save here</button>
      <button onClick={() => { const next = window.prompt('New name', p.name); if (next && next !== p.name) edit({ op: 'rename', id: p.id, name: next }); }}>Rename</button>
      <button className="risky" onClick={() => window.confirm(`Delete the place ${p.name}?`) && edit({ op: 'delete', id: p.id })}>Delete</button>
    </div>)}
    <div className="setup-row">
      {missing.map((s) => <button key={s} onClick={() => edit({ op: 'save', name: s })}>Save here as {s}</button>)}
      <form onSubmit={(e) => { e.preventDefault(); if (name.trim()) { edit({ op: 'save', name }); setName(''); } }}>
        <input aria-label="Name of a new place" placeholder="Another place" maxLength={40} value={name} onChange={(e) => setName(e.target.value)} />
        <button disabled={!name.trim()}>Save here</button></form>
    </div>
  </div>;
}

// What is written now, as far as the worker publishes it: the whole record if it does (`md`), else the centre and the last record of a save.
function storedNow(setup, det) {
  const md = setup?.md?.[det], record = [...(setup?.saved || [])].reverse().find((r) => (r.what || r.kind) === 'center' && r.det === det && !r.undone);
  return { centre: md?.beam_centre ?? setup?.centre?.[det], distance: md?.sdd ?? record?.distance, bs: md?.bs && `${md.bs} X ${mm(md.bs_x)}`, energy: md?.energy ?? record?.energy, when: md?.when ?? record?.at };
}

// The direct beam as it will be written, next to what is written now. The centre can be typed.
function SaveCenter({ c, det }) {
  const { setup, status } = c, last = setup?.last?.[det], measured = measuredCentre(last), seed = measured || setup?.centre?.[det];
  const [typed, setTyped] = useState(null);
  useEffect(() => setTyped(null), [last?.uid]);
  const text = typed || (seed ? seed.map((v) => String(Number(v.toFixed(2)))) : ['', '']), [x, y] = text.map(Number);
  const limit = det === 'saxs' ? [1474, 1678] : [Infinity, Infinity];
  const valid = text.every((t) => t.trim() !== '') && x >= 0 && y >= 0 && x <= limit[0] && y <= limit[1];
  const now = storedNow(setup, det), bs = setup?.beamstop, w = setup?.waxs_beamstop;
  const next = { distance: last?.distance, bs: det === 'saxs' ? bs && `${bs.kind} X ${mm(bs.x)}` : w && `waxs X ${mm(w.x)}`, energy: status?.energy };
  const row = (name, before, after, differs) => <tr className={differs ? 'changed' : ''}><th scope="row">{name}</th><td>{before ?? '—'}</td><td>{after ?? '—'}</td></tr>;
  const dist = (v) => (Number.isFinite(v) ? `${Number(v.toFixed(1))} mm` : null), ev = (v) => (Number.isFinite(v) ? `${v.toFixed(0)} eV` : null);
  return <div className="setup-save">
    <table><thead><tr><th /><th>Stored now{now.when ? `, ${when(now.when)}` : ''}</th><th>Will be stored</th></tr></thead><tbody>
      {row('Beam centre', now.centre && pixels(now.centre), <span className="setup-centre">
        {['x', 'y'].map((axis, i) => <input key={axis} type="number" step="any" aria-label={i ? 'Direct beam row (pixels)' : 'Direct beam column (pixels)'} title={i ? 'Row (pixels)' : 'Column (pixels)'} value={text[i]}
          onChange={(e) => setTyped(i ? [text[0], e.target.value] : [e.target.value, text[1]])} />)}</span>,
        !now.centre || (valid && Math.hypot(x - now.centre[0], y - now.centre[1]) > 0.05))}
      {row('Distance', dist(now.distance), dist(next.distance), Number.isFinite(now.distance) && Math.abs(now.distance - next.distance) > 1)}
      {row('Beamstop', now.bs, next.bs, now.bs && now.bs !== next.bs)}
      {row('Energy', ev(now.energy), ev(next.energy), Number.isFinite(now.energy) && Math.abs(now.energy - next.energy) > 1)}
    </tbody></table>
    <small>{measured ? 'The centre is where the last direct beam shot found the beam. Type another one if you know better.' : last?.direct && isDark(last) ? 'The last direct beam shot was taken without beam: its centre is not offered. Type the centre or click in the picture.' : 'No direct beam shot yet: type the centre or click in the picture.'}
      {' '}Distance, beamstop and energy are written as they are when you press.</small>
    {!valid && <p className="setup-why">The centre must be two numbers inside the picture{det === 'saxs' ? ' (column 0 to 1474, row 0 to 1678)' : ''}.</p>}
    <div className="setup-row"><button className="primary" disabled={!valid || !c.offers('setup_move')} onClick={() => c.act(det === 'saxs' ? 'center' : 'wcenter', { action: 'save_center', det, x, y })}>Save as the direct beam</button></div>
  </div>;
}

function Result({ det, last }) {
  if (!last) return <p className="setup-line">{det.toUpperCase()}: no shot yet.</p>;
  const dark = isDark(last), v = dark ? '' : level(last.peak_rate);
  return <p className={`setup-result ${v}`}><b>{det.toUpperCase()}</b> {last.direct ? 'direct beam' : 'shot'}{last.label ? ` “${last.label}”` : ''}: peak <b>{rate(last.peak_rate)}</b> counts/pixel/s
    at {pixels(last.peak)}, {last.exposure} s, attenuation {factorName(last.attenuation)} · {when(last.at)}
    {dark && <strong> Taken without beam: only a try-out.</strong>}
    {v === 'danger' && <strong> Too high: add attenuation now.</strong>}{v === 'warn' && <strong> High: be careful with the next step.</strong>}
    {last.analysis?.n_saturated > 0 && <strong> {last.analysis.n_saturated} pixels are full: the peak is higher than it reads.</strong>}
    {last.direct && last.analysis?.contained === false && <strong> The beam is not fully inside the picture.</strong>}</p>;
}

const Next = ({ c, n }) => <button className="setup-next" onClick={(e) => { e.stopPropagation(); c.next(n); }} title="Ticks this step as done and goes to the next one">{n === 15 ? 'All done' : 'Next step'} ▸</button>;
const Mark = ({ c, n }) => <button className={`setup-tick ${c.done[n] ? 'done' : ''}`} role="checkbox" aria-checked={Boolean(c.done[n])} aria-label={`Step ${n} done`}
  title={c.done[n] ? `Done${c.done[n].by ? ` by ${c.done[n].by}` : ''}, ${when(c.done[n].at)}. Press to take the tick away` : 'Press to tick this step as done'}
  onClick={(e) => { e.preventDefault(); e.stopPropagation(); c.done[n] ? c.untick(n) : c.act('tick', { action: 'step', n, done: true }); }}>{c.done[n] ? '✓' : n}</button>;

// A step that Phoebus or the hall does: one line, nothing to open.
const Phoebus = ({ c, n, children }) => <div className={`setup-step phoebus ${c.current === n ? 'current' : ''}`} data-step={n} onClick={() => c.select(n)}>
  <Mark c={c} n={n} /><span>{children}</span>{c.current === n && <Next c={c} n={n} />}</div>;

function Step({ c, n, title, summary, children }) {
  return <details className={`setup-step ${c.current === n ? 'current' : ''}`} data-step={n} open={c.isOpen(n)}>
    <summary onClick={(e) => { e.preventDefault(); c.select(n); }}><i className="chevron" aria-hidden="true" /><Mark c={c} n={n} /><span className="title">{title}</span><small>{summary[n]}</small></summary>
    <div className="setup-body">{children}<div className="setup-row"><Next c={c} n={n} /></div></div></details>;
}

export function Steps({ c }) {
  const { status, setup, state } = c, att = status?.attenuation, bs = setup?.beamstop, w = setup?.waxs_beamstop, energy = status?.energy;
  const safe = att != null && att >= 1e3, closed = status?.shutters?.fast === 'closed';
  const [energyText, setEnergyText] = useState('16150'), [stepText, setStepText] = useState('0.1'), [arcText, setArcText] = useState('0');
  const [snapshot, setSnapshot] = useState(''), [copied, setCopied] = useState(false);
  const det = c.tab === 'waxs' ? 'waxs' : 'saxs', last = setup?.last?.[det];
  const next = stepLess(att), expected = predict(last, status, bs, next);
  const axis = bs ? `${bs.kind}_x` : null, step = Number(stepText);
  const moveWhy = !c.offers('setup_move') ? '' : !closed ? 'The fast shutter must be closed.' : !safe ? 'The attenuation must be 1e3 or more.' : '';
  const shut = status?.shutters?.photon === 'closed', noBeam = setup?.beam === false, lastDark = isDark(last);
  const blind = noBeam && !shut; // shutter open, nothing coming: the worker wants 1e6 at least
  const lessOk = next != null && (shut || (blind ? next >= 1e6 : expected == null ? next >= 1e6 : expected <= SHOT_LIMIT));
  const bsOut = Boolean(bs && bs.state !== 'in'), shotWhy = bsOut ? 'The beamstop is out.' : '';
  const shoot = (which, extra = {}) => c.act('shot', { action: 'shot', det: which, exposure: Number(c.exposure), ...extra });
  const exposureOk = Number(c.exposure) > 0;
  const waxsOff = ['vented', 'venting', 'pumping', 'between', 'failed', 'cancelled'].includes(status?.chamber?.state) ? 'The WAXS detector is off, because the chamber is not pumped: only SAXS works now.' : '';
  const savedWhy = bs && Math.abs(bs.x - bs.saved_x) > 0.3 ? 'The beamstop is not at its saved place (more than 0.3 mm off). Save its position first, or move it back.' : '';
  const foils = (value) => c.act('attenuation', { device: 'attenuation', value }, 'setpoint');
  const canFoils = c.ready && c.offersMove('attenuation');
  const overFor = (f) => f < (att ?? 0) && predict(last, status, bs, f) >= DANGER;
  const proposal = setup?.scan, middle = proposal?.fit?.centre ?? proposal?.fit?.center ?? proposal?.centre;
  const summary = {
    3: energy == null ? '' : `${energy.toFixed(0)} eV`, 6: `feedback ${feedbackWords(status?.feedback)}`, 7: c.places.find((p) => p.name === 'YAG') ? 'YAG saved' : 'no YAG place yet',
    9: `attenuation ${factorName(att)}`, 10: setup?.last?.saxs || setup?.last?.waxs ? `last shot ${when(Math.max(setup.last.saxs?.at || 0, setup.last.waxs?.at || 0))}` : 'no shot yet',
    11: bs ? `${bs.kind} ${bs.state}, ${mm(bs.x, 2)}, saved ${mm(bs.saved_x, 2)}` : '', 12: setup?.centre?.saxs ? `saved ${pixels(setup.centre.saxs)}` : 'not saved yet',
    13: w ? `arc ${w.arc}°, beamstop ${mm(w.x - w.expected_x, 2)} from the formula` : '', 14: setup?.last?.saxs?.label === 'AgB' ? `shot ${when(setup.last.saxs.at)}` : '',
    15: c.answers.snapshot ? 'snapshot saved' : '',
  };
  return <div className="setup-steps">
    <div className="setup-head">
    {setup?.beam === false && <p className="setup-calm" role="status">There is no beam now. With the photon shutter closed you can try everything; such pictures are not used for anything.</p>}
    <p className="setup-progress">{Object.keys(c.done).length} of 15 steps done. <button onClick={c.startOver} disabled={!Object.keys(c.done).length} title="Takes all ticks away, for everybody">Start over</button></p>
    <p className="setup-why setup-busy" role="status">{c.busyWhy}</p>
    </div>
    <Phoebus c={c} n={1}>Interlocks and front end shutter: by hand, in the hall.</Phoebus>
    <Phoebus c={c} n={2}>Beam monitor 2 (XBPM2) reads {rate(status?.xbpm2)}; the fluorescent screen (FS): Phoebus.</Phoebus>
    <Step c={c} summary={summary} n={3} title="Energy, without the feedback">
      <Words>The feedback is switched off and stays off: there is no beam to follow yet.</Words>
      <div className="setup-row"><label>Energy (eV) <input type="number" step="any" value={energyText} aria-label="Energy (eV)" onChange={(e) => setEnergyText(e.target.value)} /></label>
        <button disabled={!c.ready || !c.offers('setup_energy') || !(Number(energyText) > 0)} onClick={() => c.act('energy', { action: 'energy', energy: Number(energyText) })}>Set the energy</button></div>
      <Missing plans={c.lacking('setup_energy')} /><Note c={c} step="energy" />
    </Step>
    <Phoebus c={c} n={4}>Perhaps load the snapshot of this energy: Phoebus.</Phoebus>
    <Phoebus c={c} n={5}>Monitor positions, mirrors, mono by hand until there is flux: Phoebus.</Phoebus>
    <Step c={c} summary={summary} n={6} title="Monochromator feedback (DCM), both loops">
      <Words>Now: {feedbackWords(status?.feedback)}.</Words>
      <div className="setup-row"><button disabled={!c.ready || !c.offers('feedback_on')} onClick={() => c.act('feedback', { action: 'feedback', on: true })}>Feedback on</button>
        <button disabled={!c.ready || !c.offers('feedback_off')} onClick={() => c.act('feedback', { action: 'feedback' })}>Feedback off</button></div>
      <Missing plans={c.lacking('feedback_on', 'feedback_off')} /><Note c={c} step="feedback" />
    </Step>
    <Step c={c} summary={summary} n={7} title="YAG screen into the camera centre">
      <Words>Click the YAG in the On-axis camera picture, then click it again to move there. Or go to the place YAG. Save places here: both stages, kept for everybody.</Words>
      <Places c={c} /><Missing plans={c.lacking('move_stages')} /><Note c={c} step="places" />
    </Step>
    <Step c={c} summary={summary} n={8} title="Fast shutter open: the beam on the YAG">
      <Words>Tweak beam monitor 3 X and Y in Phoebus (it reads {rate(status?.xbpm3)}). Close the fast shutter afterwards.</Words>
      <Shutter status={status} state={state} staff post={c.post} />
    </Step>
    <Step c={c} summary={summary} n={9} title="Attenuation about 1e6, blank place or AgB" open>
      <Words>Fast shutter closed ({closed ? 'it is' : 'it is not'}). Attenuation now <b>{factorName(att)}</b>. AgB is silver behenate, a powder for calibration.</Words>
      <div className="setup-ladder" role="group" aria-label="Attenuation">
        {LADDER.map((f) => <button key={f} aria-pressed={same(att, f)} disabled={!canFoils || overFor(f)}
          title={overFor(f) ? `The last shot predicts about ${rate(predict(last, status, bs, f))} counts/pixel/s: too much` : `Set the foils to ${factorName(f)}`}
          onClick={() => foils(f)}>{factorName(f)}</button>)}
        <button disabled={!canFoils || next == null || overFor(next)} onClick={() => foils(next)}>One step less{next ? ` (${factorName(next)})` : ''}</button>
      </div>
      {expected != null && next != null && <p className={`setup-result ${level(expected)}`}>From the last {det.toUpperCase()} shot, one step less ({factorName(next)}) would give a peak of about <b>{rate(expected)}</b> counts/pixel/s.
        {expected >= DANGER ? ' That is over the limit.' : expected >= WARN ? ' That is high.' : ''}{expected > SHOT_LIMIT && ' The worker would not take a picture at that.'}</p>}
      {!shut && !noBeam && (isDark(setup?.last?.saxs) && setup?.last?.saxs || isDark(setup?.last?.waxs) && setup?.last?.waxs) && <p className="setup-why">After a picture without beam the next real one starts at 1e6 again.</p>}
      {!c.offersMove('attenuation') && <p className="setup-why">The worker does not offer setting the attenuation from here yet, so these buttons are off.</p>}
      {next == null && att != null && <p className="setup-why">There is no attenuation to take away: One step less is off.</p>}
      {LADDER.some(overFor) && <p className="setup-why">Off: {LADDER.filter(overFor).map(factorName).join(', ')}. The last picture predicts over {rate(DANGER)} counts/pixel/s there.</p>}
      <p className="setup-line"><GoTo c={c} /></p>
      <Missing plans={c.lacking('move_stages')} /><Note c={c} step="attenuation" /><Note c={c} step="places" />
    </Step>
    <Step c={c} summary={summary} n={10} title="Pictures of SAXS and WAXS" open>
      <Words>Until the tails of the beam show beside the beamstop. SAXS first, then WAXS.</Words>
      <div className="setup-row"><Exposure c={c} />
        {['saxs', 'waxs', 'both'].map((which) => <button key={which} disabled={!c.ready || !c.offers('setup_shot') || !exposureOk || Boolean(shotWhy) || Boolean(which !== 'saxs' && waxsOff)} onClick={() => shoot(which)}>{which === 'both' ? 'Both pictures' : `${which.toUpperCase()} picture`}</button>)}
        <button disabled={!c.ready || !c.offers('setup_shot') || !exposureOk || Boolean(shotWhy) || !lessOk} title="Set the next lower attenuation and take the picture in one go: the worker checks the predicted peak first"
          onClick={() => shoot(det, { attenuation: next })}>One step less, then a {det.toUpperCase()} picture</button></div>
      {waxsOff && <p className="setup-why">{waxsOff}</p>}
      {bsOut && <p className="setup-why">The beamstop is out. {c.keepFoils ? <>The attenuation stays. <button disabled={!c.can('setup_back')} onClick={() => c.act('bsin', { action: 'beamstop_in' })}>Put the beamstop in</button></>
        : 'The worker cannot put it in and keep the attenuation yet: it needs the new profile.'}</p>}
      <Note c={c} step="bsin" />
      {!shotWhy && next == null && att != null && <p className="setup-why">There is no attenuation to take away: One step less is off.</p>}
      {!shotWhy && next != null && !shut && next < 1e6 && (blind || expected == null) && <p className="setup-why">{blind ? 'There is no beam now and the photon shutter is open, so a picture needs an attenuation of 1e6 or more.'
        : last && lastDark ? 'The last picture was taken without beam, so the next real one starts at 1e6 again.' : 'No earlier picture at this energy and beamstop place: take one at 1e6 or more first.'}</p>}
      <StartWaxs status={status} state={c.state} post={(path, body) => c.act('shot', body, path)} />
      <Result det="saxs" last={setup?.last?.saxs} /><Result det="waxs" last={setup?.last?.waxs} />
      <Missing plans={c.lacking('setup_shot')} /><Note c={c} step="shot" />
    </Step>
    <Step c={c} summary={summary} n={11} title="Centre the SAXS beamstop">
      {bs ? <Words>{bs.kind === 'rod' ? 'Rod' : 'Pin'} X is <b>{mm(bs.x, 2)}</b>, saved at {mm(bs.saved_x, 2)}. The beamstop is {bs.state}.</Words> : <Words>The beamstop position is not published yet.</Words>}
      <div className="setup-row"><label>Step (mm) <input type="number" min="0.001" step="any" value={stepText} aria-label="Beamstop step (mm)" onChange={(e) => setStepText(e.target.value)} /></label>
        {[['◀ Left', -1], ['Right ▶', 1]].map(([name, dir]) => <button key={name} disabled={!c.ready || !c.offers('setup_move') || !bs || !(step > 0) || Boolean(moveWhy)}
          title="Moves the shadow in the picture" onClick={() => c.act('beamstop', { action: 'move', axis, value: Number((bs.x + shadowStep(dir, step)).toFixed(4)) })}>{name}</button>)}
        <button disabled={!c.ready || !c.offers('setup_scan_beamstop') || Boolean(moveWhy)} onClick={() => c.act('beamstop', { action: 'scan', det: 'saxs' })}>Scan across the beam</button></div>
      {moveWhy && <p className="setup-why">{moveWhy}</p>}
      {proposal && <p className="setup-line">{Number.isFinite(middle)
        ? <>Scan: the beam is centred at {mm(middle, 2)}. <button disabled={!c.ready || !c.offers('setup_move') || Boolean(moveWhy)} onClick={() => c.act('beamstop', { action: 'move', axis, value: middle })}>Move there</button> Nothing is saved.</>
        : `Scan: ${proposal.text || 'no clear result'}.`}</p>}
      <div className="setup-row"><button className="primary" disabled={!c.offers('setup_move') || bs?.state !== 'in'} onClick={() => c.act('beamstop', { action: 'save_beamstop' })}>Save this position</button>
        <button disabled={!c.offers('setup_move') || Boolean(undoWhy(setup))} title="Takes back the last save of a beamstop position, a direct beam or a WAXS offset, once" onClick={() => c.act('beamstop', { action: 'undo' })}>Undo the last save</button></div>
      {undoWhy(setup) && <p className="setup-why">{undoWhy(setup)}</p>}
      {bs && bs.state !== 'in' && <p className="setup-why">Saving needs the beamstop in: it is {bs.state}.</p>}
      {bs && !(step > 0) && <p className="setup-why">Enter a step above 0 mm: Left and Right are off.</p>}
      <Missing plans={c.lacking('setup_move', 'setup_scan_beamstop')} /><Note c={c} step="beamstop" />
    </Step>
    <Step c={c} summary={summary} n={12} title="Direct beam: where is it?">
      <Words>Alignment mode: the worker chooses the attenuation with short test pictures, takes the beamstop out for one picture and puts it back. The beamstop must be at its saved place: save it first (step 11).</Words>
      <div className="setup-row"><Exposure c={c} /><button disabled={!c.ready || !c.offers('setup_direct_beam') || !exposureOk || Boolean(savedWhy)} onClick={() => c.act('direct', { action: 'direct_beam', det: 'saxs', exposure: Number(c.exposure) })}>SAXS direct beam shot</button></div>
      {savedWhy && <p className="setup-why">{savedWhy}</p>}
      {last?.direct && det === 'saxs' && <Result det="saxs" last={last} />}
      <SaveCenter c={c} det="saxs" />
      <Words>Or click in the SAXS picture to propose another place, and accept it under the picture. Saved now: {setup?.centre?.saxs ? pixels(setup.centre.saxs) : 'nothing'}.</Words>
      <Missing plans={c.lacking('setup_direct_beam', 'setup_move')} /><Note c={c} step="direct" /><Note c={c} step="center" />
    </Step>
    <Step c={c} summary={summary} n={13} title="WAXS: the same again, beamstop offset">
      {waxsOff && <p className="setup-why">{waxsOff}</p>}
      <Words>The WAXS beamstop X follows the arc by a formula. If it is off, the motor offset changes so that it is right at every angle. Look at a few angles.</Words>
      <div className="setup-row"><label>Arc (°) <input type="number" step="any" value={arcText} aria-label="WAXS arc (°)" onChange={(e) => setArcText(e.target.value)} /></label>
        <button disabled={!c.ready || !c.offersMove('waxs')} onClick={() => c.act('arc', { device: 'waxs', value: Number(arcText) }, 'setpoint')}>Move the arc</button>
        <button disabled={!c.ready || !c.offers('setup_direct_beam') || !exposureOk || Boolean(savedWhy) || Boolean(waxsOff)} onClick={() => c.act('waxs', { action: 'direct_beam', det: 'waxs', exposure: Number(c.exposure) })}>WAXS direct beam shot</button></div>
      {!c.offersMove('waxs') && <p className="setup-why">The worker does not offer moving the WAXS arc from here yet.</p>}
      {!w && <p className="setup-why">The WAXS beamstop position is not published yet: The beamstop is right here is off.</p>}
      {w && <Words>Arc {w.arc}°: the beamstop X reads {mm(w.x)}, the formula says {mm(w.expected_x)}.</Words>}
      <div className="setup-row"><button disabled={!c.offers('setup_move') || !w} onClick={() => window.confirm(`At arc ${w.arc}° the beamstop X reads ${mm(w.x)} and the formula says ${mm(w.expected_x)}.\n\n`
        + `The motor offset will change by ${mm(w.expected_x - w.x)} so that it reads ${mm(w.expected_x)} here. Nothing moves, and it is right at every angle afterwards. Undo takes it back once.`) && c.act('waxs', { action: 'waxs_here' })}>The beamstop is right here</button></div>
      {setup?.last?.waxs?.direct && <Result det="waxs" last={setup.last.waxs} />}
      {setup?.last?.waxs?.direct && <SaveCenter c={c} det="waxs" />}
      <Note c={c} step="wcenter" />
      <Missing plans={c.lacking('setup_direct_beam', 'setup_move')} /><Note c={c} step="waxs" /><Note c={c} step="arc" />
    </Step>
    <Step c={c} summary={summary} n={14} title="AgB with SAXS and WAXS">
      <p className="setup-line"><GoTo c={c} /></p>
      <div className="setup-row"><Exposure c={c} /><button disabled={!c.ready || !c.offers('setup_shot') || !exposureOk || Boolean(shotWhy) || Boolean(waxsOff)} onClick={() => shoot('both', { label: 'AgB' })}>Shot of both, labelled AgB</button></div>
      {waxsOff && <p className="setup-why">{waxsOff}</p>}
      <Missing plans={c.lacking('setup_shot')} /><Note c={c} step="shot" />
    </Step>
    <Step c={c} summary={summary} n={15} title="Snapshot and Olog">
      <div className="setup-row"><input aria-label="Name of the snapshot" value={snapshot} placeholder={`Setup ${energy ? energy.toFixed(0) + ' eV' : ''}, ${new Date().toLocaleDateString()}`} maxLength={80} onChange={(e) => setSnapshot(e.target.value)} />
        <button onClick={() => c.act('snapshot', { action: 'snapshot', name: snapshot.trim() || `Setup ${energy ? energy.toFixed(0) + ' eV' : ''}, ${new Date().toLocaleDateString()}` })}>Save a beam position snapshot</button></div>
      <Note c={c} step="snapshot" />
      <textarea className="setup-olog" readOnly rows={7} aria-label="Text for the Olog" value={ologText({ status, setup, places: c.places, snapshot: c.answers.snapshot?.name })} />
      <div className="setup-row"><button onClick={async () => { await navigator.clipboard.writeText(document.querySelector('.setup-olog').value); setCopied(true); setTimeout(() => setCopied(false), 3000); }}>Copy the text</button>
        {copied && <small role="status">Copied. Paste it into the Olog.</small>}</div>
    </Step>
  </div>;
}
