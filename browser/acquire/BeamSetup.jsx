import React, { useEffect, useRef, useState } from 'react';
import { Camera, request, usePoll } from './app';
import { palettes } from '../contrast';
import { DetectorPicture } from './SetupPicture';
import { Steps } from './SetupSteps';
import { usePersisted } from './usePersisted';
import { beamstopNow, factorName, feedbackWords, measuredCentre, mm, rate, shadowToMm } from './setupLogic';

const BUSY = ['sending', 'accepted', 'unknown'];
const EXPANDS = new Set([3, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15]); // the others are one line: Phoebus or the hall
const STEP_TAB = { 7: 'camera', 8: 'camera', 9: 'camera', 10: 'saxs', 11: 'saxs', 12: 'saxs', 13: 'waxs', 14: 'saxs' }; // the picture a step is about
const PLAN_STEP = { setup_energy: 'energy', feedback_on: 'feedback', feedback_off: 'feedback', move_stages: 'places', setup_shot: 'shot', setup_move: 'beamstop', setup_scan_beamstop: 'beamstop', setup_back: 'back' };
const stepOf = (c) => (c?.plan === 'mv' ? { attenuation: 'attenuation', waxs: 'arc' }[c.device] : c?.plan === 'setup_direct_beam' ? (c.value === 'waxs' ? 'waxs' : 'direct') : c?.plan === 'setup_back' && c.value === 'beamstop in' ? 'bsin' : PLAN_STEP[c?.plan]);
const TABS = [['camera', 'On-axis camera'], ['saxs', 'SAXS'], ['waxs', 'WAXS']];

const words = (v) => (v == null || typeof v !== 'object' ? String(v ?? '') : Object.entries(v).map(([k, x]) => `${k.replaceAll('_', ' ')} ${typeof x === 'number' ? Number(x.toPrecision(5)) : Array.isArray(x) ? `(${x.join(', ')})` : x}`).join(', '));

const answer = (action, r) => (action === 'snapshot' ? `Saved the snapshot “${r?.name}”.${r?.unreadable?.length ? ` Not readable: ${r.unreadable.join(', ')}.` : ''}`
  : action === 'waxs_here' && r?.new_offset != null ? `The offset changed from ${Number(r.old_offset.toFixed(3))} to ${Number(r.new_offset.toFixed(3))} mm: the beamstop now reads ${mm(r.expected_x)} at ${r.arc}°.`
    : `Done: ${words(r) || 'saved'}.`);

function Strip({ status, setup }) {
  const bs = setup?.beamstop, att = status?.attenuation, fast = status?.shutters?.fast, photon = status?.shutters?.photon, fb = status?.feedback;
  const chips = [
    ['Ring', status?.ring_current == null ? '—' : `${status.ring_current.toFixed(0)} mA`, status?.ring_current < 1 ? 'bad' : '', 'Stored current in the ring'],
    ['Energy', status?.energy == null ? '—' : `${status.energy.toFixed(0)} eV`],
    ['Beam monitor 2', rate(status?.xbpm2), '', 'XBPM2, an X-ray beam position monitor: the sum of its signals'],
    ['Beam monitor 3', rate(status?.xbpm3), '', 'XBPM3, an X-ray beam position monitor: the sum of its signals'],
    ['Feedback', feedbackWords(fb), fb?.pitch && fb?.roll ? 'good' : '', 'Pitch and roll feedback of the monochromator'],
    ['Photon shutter', photon || 'unknown', photon === 'open' ? 'warn' : ''],
    ['Fast shutter', fast || 'unknown', fast === 'open' ? 'bad' : ''],
    ['Attenuation', factorName(att), att != null && att >= 1e3 ? 'warn' : '', 'Foils in the beam: how many times weaker it is'],
    ['Beamstop', bs ? `${bs.kind} ${bs.state}, ${mm(bs.x, 2)}` : '—', bs && bs.state !== 'in' ? 'bad' : ''],
    ['WAXS arc', status?.waxs_arc == null ? '—' : `${status.waxs_arc.toFixed(1)}°`],
  ];
  return <div className="setup-strip" role="group" aria-label="Readings">
    {chips.map(([label, value, tone, title]) => <span key={label} className={`chip ${tone || ''}`} title={title}><small>{label}</small><b>{value}</b></span>)}
  </div>;
}

export default function BeamSetup({ state, staff }) {
  const [status] = usePoll('beamline-status', 2000), [data] = usePoll('setup-state', 2000);
  const setup = data?.published && { ...data.published, beamstop: beamstopNow(data.published.beamstop) }, places = data?.places || [];
  const [tab, setTab] = usePersisted('smi.setup.tab', 'camera');
  // At most one step is open, and none when the page is opened. Only a click opens one.
  const [open, setOpen] = useState(null), [exposure, setExposure] = usePersisted('smi.setup.exposure', '1');
  const [log, setLog] = usePersisted('smi.setup.log', true), [scale, setScale] = usePersisted('smi.setup.scale', 'Viridis'), [limits, setLimits] = useState(null);
  const [tool, setTool] = useState('direct'), [proposal, setProposal] = useState(null), [ticks, setTicks] = useState(null), [current, setCurrent] = usePersisted('smi.setup.current', 1);
  const [pending, setPending] = useState(''), [receipt, setReceipt] = useState(null), [notes, setNotes] = useState({}), [answers, setAnswers] = useState({});
  const top = useRef(null), page = useRef(null);
  useEffect(() => setTicks(null), [data]);
  useEffect(() => { // bars at the top grow when the fast shutter is open: stay below them
    const bars = document.querySelector('.control-top');
    if (!bars) return undefined;
    const watch = new ResizeObserver(() => page.current?.style.setProperty('--bars', `${bars.offsetHeight}px`));
    watch.observe(bars);
    return () => watch.disconnect();
  }, []);
  useEffect(() => { // the reminder after a long move of the 2M leads to the step of the beamstop
    const focus = () => {
      const n = Number(sessionStorage.getItem('smi.setup.focus'));
      if (!n) return;
      sessionStorage.removeItem('smi.setup.focus');
      show(n, true);
    };
    focus();
    window.addEventListener('smi:setup-focus', focus);
    return () => window.removeEventListener('smi:setup-focus', focus);
  }, []);
  useEffect(() => { // the room below the bars is the picture and the steps
    const timer = setTimeout(() => top.current?.scrollIntoView({ block: 'start' }), 300);
    return () => clearTimeout(timer);
  }, []);
  useEffect(() => { setProposal(null); setLimits(null); }, [tab]);
  const caps = state?.capabilities, plans = caps?.plans || [], bs = setup?.beamstop, att = status?.attenuation;
  const command = receipt && (!state?.command || receipt.sent_at > state.command.sent_at) ? receipt : state?.command;
  const ready = Boolean(state?.connected && state?.idle && !pending && !BUSY.includes(command?.state));
  const offers = (...names) => names.every((n) => plans.includes(n));
  const commandStep = command && (receipt?.sent_at === command.sent_at ? receipt.step : stepOf(command));
  function show(n, opened) {
    setCurrent(n);
    setOpen(opened && EXPANDS.has(n) ? n : null);
    if (STEP_TAB[n]) setTab(STEP_TAB[n]);
    setTimeout(() => { // only the list scrolls, never the page, and only as far as needed
      const step = document.querySelector(`[data-step="${n}"]`), list = step?.closest('.setup-right');
      if (!list) return;
      const s = step.getBoundingClientRect(), l = list.getBoundingClientRect(), head = list.querySelector('.setup-head')?.offsetHeight || 0;
      if (s.top < l.top + head) list.scrollTop -= l.top + head - s.top;
      else if (s.bottom > l.bottom) list.scrollTop += Math.min(s.bottom - l.bottom, s.top - l.top - head);
    }, 60);
  }
  const c = {
    status, setup, state, places, tab, ready, exposure, setExposure, answers, offers, lacking: (...names) => names.filter((n) => caps && !plans.includes(n)),
    can: (plan) => ready && plans.includes(plan), offersMove: (device) => plans.includes('mv') && Boolean(caps?.setpoints?.includes(device)),
    busyWhy: state?.connected ? (!ready ? (state.idle_blocker ? `Wait: ${state.idle_blocker.charAt(0).toLowerCase()}${state.idle_blocker.slice(1)}. The buttons that move something are off.` : 'Wait: the last command is not finished. The buttons that move something are off.') : '') : 'The queue server is not connected: the buttons are off.',
    done: ticks ?? data?.steps ?? {}, current, isOpen: (n) => open === n,
    select: (n) => show(n, open !== n),
    next(n) { c.act('tick', { action: 'step', n, done: true }); show(Math.min(n + 1, 15), n < 15); },
    untick: (n) => c.act('tick', { action: 'step', n, done: false }),
    startOver() { c.act('tick', { action: 'steps_clear' }); show(1); },
    outcome: (step) => notes[step] || answers[step] || (commandStep === step && command ? (BUSY.includes(command.state) ? { text: 'Working…' }
      : command.state === 'finished' && command.outcome === 'completed' ? { text: `Done, ${new Date(command.sent_at * 1000).toLocaleTimeString()}.` }
        : { text: `Did not work: ${command.message || command.outcome || command.state}`, bad: true }) : null),
    post: async (path, body) => {
      try { await request(path, undefined, 'POST', body); return ''; } catch (err) { return err.message; }
    },
    async act(step, body, path = 'setup') {
      setNotes((n) => ({ ...n, [step]: null }));
      setAnswers((a) => ({ ...a, [step]: null }));
      setPending(step);
      try {
        const reply = await (await request(path, undefined, 'POST', body)).json();
        if (reply.steps) setTicks(reply.steps);
        if (reply.state) setReceipt({ ...reply, step });
        else if ('result' in reply) setAnswers((a) => ({ ...a, [step]: { text: answer(body.action, reply.result), name: body.name } }));
      } catch (err) {
        setNotes((n) => ({ ...n, [step]: { text: err.message, bad: true } }));
      } finally {
        setPending('');
      }
    },
  };
  const interrupted = data?.interrupted, out = Boolean(interrupted) || Boolean(bs && bs.state !== 'in'), keepFoils = data?.keep_foils !== false;
  c.keepFoils = keepFoils;
  const finish = () => window.confirm(att != null && att > 1.25 ? `The attenuation of ${factorName(att)} is taken out. Is the setup done?` : 'The beamstop is put in and checked. Is the setup done?') && c.act('back', { action: 'back' });
  const det = tab === 'camera' ? null : tab, last = det && setup?.last?.[det], saved = det && setup?.centre?.[det];
  const reference = measuredCentre(last) || saved;
  // A click proposes; this works out what accepting it would do.
  let accept = null;
  if (proposal && det) {
    const [x, y] = proposal;
    if (tool === 'direct') accept = { text: `Direct beam at column ${x}, row ${y}${saved ? `, ${Math.hypot(x - saved[0], y - saved[1]).toFixed(1)} pixels from the saved one` : ''}.`, label: 'Accept as the direct beam', run: () => c.act('accept', { action: 'save_center', det, x, y }), can: offers('setup_move'), why: offers('setup_move') ? '' : 'The worker does not offer the setup functions yet.' };
    else if (bs && reference) {
      const value = Number((bs.x + shadowToMm(reference[0] - x)).toFixed(4));
      accept = { text: `Beamstop middle at column ${x}; the beam is at ${reference[0].toFixed(1)}. Moving the beamstop X from ${mm(bs.x, 2)} to ${mm(value, 2)} brings them together.`, label: `Move the beamstop to ${mm(value, 2)}`,
        run: () => c.act('accept', { action: 'move', axis: `${bs.kind}_x`, value }), can: c.ready && offers('setup_move') && att >= 1e3 && status?.shutters?.fast === 'closed',
        why: !offers('setup_move') ? 'The worker does not offer setup_move yet.' : !(att >= 1e3) ? 'Off: the attenuation must be 1e3 or more.' : status?.shutters?.fast !== 'closed' ? 'Off: the fast shutter must be closed.' : !c.ready ? 'Off: the worker is busy.' : '' };
    } else accept = { text: 'Save or measure a direct beam first: the beamstop is centred on it.', can: false };
  }
  return <section className="beam-setup" aria-label="Beam setup" ref={page}>
    <div className="setup-top" ref={top}>
      <Strip status={status} setup={setup} />
      <div className="setup-back">
        {out && keepFoils
          ? <button className="primary urgent" disabled={!c.can('setup_back')} onClick={() => c.act('bsin', { action: 'beamstop_in' })}>Put the beamstop in</button>
          : <button className={out ? 'primary urgent' : ''} disabled={!c.can('setup_back')} onClick={finish}>{out ? 'Put the beamstop in, attenuators out' : 'Finish: beamstop in, attenuators out'}</button>}
        <small>{caps && !plans.includes('setup_back') ? 'The worker does not offer setup_back yet.'
          : out ? (keepFoils ? 'The attenuation stays, to go on.' : 'The worker needs the new profile to keep the attenuation: this takes it out too.')
            : 'Puts the beamstop in and takes the attenuators out, to measure.'}</small>
        <div className="setup-notes">
          {state?.idle_blocker && !ready && <small role="status">{state.idle_blocker}.</small>}
          {['back', 'bsin'].map((k) => c.outcome(k) && <small key={k} className={c.outcome(k).bad ? 'bad' : ''} role="status">{c.outcome(k).text}</small>)}
        </div>
      </div>
    </div>
    {interrupted && <p className="setup-note bad" role="alert">A direct beam shot was cut off{interrupted.step ? ` (${interrupted.step})` : ''}: the beamstop may be out and the foils in. Press {keepFoils ? 'Put the beamstop in' : 'Put the beamstop in, attenuators out'}.</p>}
    {setup?.unreachable?.length > 0 && <p className="setup-alarm" role="alert">The queue server has no connection to: {setup.unreachable.join(', ')}. Reload the worker (Queue page, staff).</p>}
    {setup?.problem && <p className="setup-note bad" role="status">The worker says: {setup.problem}</p>}
    <div className="setup-grid">
      <div className="setup-left">
        <div className="setup-tabs" role="tablist">
          {TABS.map(([key, name]) => <button key={key} role="tab" aria-selected={tab === key} onClick={() => setTab(key)}>{name}</button>)}
          {tab !== 'camera' && <span className="setup-look"><label><input type="checkbox" checked={log} onChange={(e) => setLog(e.target.checked)} /> Log scale</label>
            <label>Colours <select aria-label="Colours" value={scale} onChange={(e) => setScale(e.target.value)}>{Object.keys(palettes).map((p) => <option key={p}>{p}</option>)}</select></label></span>}
        </div>
        {tab === 'camera' ? <Camera setup state={state} staff={staff} />
          : <>
            <div className="setup-view">
              <DetectorPicture key={tab} det={tab} {...{ setup, request }} look={{ log, scale, limits, setLimits }} proposal={proposal} onPick={setProposal} />
              {accept && <div className="setup-accept" role="status"><span>{accept.text}</span>
                {accept.label && <button className="primary" disabled={!accept.can} onClick={() => { accept.run(); setProposal(null); }}>{accept.label}</button>}
                {accept.why && <em>{accept.why}</em>}
                <button onClick={() => setProposal(null)}>Cancel</button></div>}
            </div>
            <div className="setup-pick">
              <span>A click proposes</span>
              <label><input type="radio" name="tool" checked={tool === 'direct'} onChange={() => setTool('direct')} /> the direct beam</label>
              {tab === 'saxs' && <label><input type="radio" name="tool" checked={tool === 'beamstop'} onChange={() => setTool('beamstop')} /> the middle of the beamstop</label>}
              <small>{accept ? '' : 'Nothing moves by a click on a picture: it only proposes.'}</small>
              {c.outcome('accept') && <small className={c.outcome('accept').bad ? 'bad' : ''}>{c.outcome('accept').text}</small>}
            </div>
          </>}
      </div>
      <div className="setup-right"><Steps c={c} /></div>
    </div>
  </section>;
}
