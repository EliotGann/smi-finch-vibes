import React, { useEffect, useRef, useState } from 'react';
import { request } from './app';

// The progress over the whole exchange. When a bar goes back first, a mark shows where the first half ends. It never goes back.
export function ExchangeProgress({ progress, back, coming }) {
  const kept = useRef(0);
  if (!progress) return null;
  kept.current = Math.max(kept.current, progress.fraction);
  const pct = Math.round(100 * kept.current);
  return <div className="exchange-progress">
    <div className="exchange-bar" role="progressbar" aria-label="Progress of the exchange" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
      <div className="fill" style={{ width: `${pct}%` }} />
      {progress.half != null && <i className="half" style={{ left: `${100 * progress.half}%` }} />}
      <b>{pct} %</b>
    </div>
    <div className="exchange-legend">
      {progress.half != null ? <><span style={{ width: `${100 * progress.half}%` }}>{back ? `${back} goes back` : 'The bar goes back'}</span><span>{coming ? `${coming} comes` : 'The next bar comes'}</span></> : <span />}
      <em>{progress.left_words}</em>
    </div>
  </div>;
}

// A command to the exchanger, its answer, and an answer that goes away by itself when it is old.
export function useExchangerCommand() {
  const [problem, setProblem] = useState(''), [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!problem) return undefined;
    const timer = setTimeout(() => setProblem(''), 20000);
    return () => clearTimeout(timer);
  }, [problem]);
  async function send(action, extra = {}, path = 'exchanger', body) {
    setBusy(true);
    setProblem('');
    try {
      await request(path, undefined, 'POST', body || { action, ...extra });
    } catch (err) {
      setProblem(err.message);
    } finally {
      setBusy(false);
    }
  }
  return { send, problem, busy };
}

export const STOP_QUESTION = 'Stop the sample exchanger? Nothing moves until staff have looked at it. The bar may be left in the gripper.';

// What happened, where the bar is, what is safe, what the queue does: in this order.
function Report({ lines }) {
  return <dl className="exchange-report">{lines.map((line) => <React.Fragment key={line.label}><dt>{line.label}</dt><dd>{line.text}</dd></React.Fragment>)}</dl>;
}

// After a recovery: the exchange that was cut off, to be done again before the scans that wait.
function GoOn({ resume, command, status }) {
  const { send, problem, busy } = command, why = resume.why || (status?.exchange?.safe?.level === 'bad' ? status.exchange.safe.text : '');
  return <div className="exchange-banner after info">
    <span>The exchange to {resume.name} was cut off. {resume.waiting ? `${resume.waiting} ${resume.waiting === 1 ? 'scan waits' : 'scans wait'} in the queue and none starts by itself.` : ''}</span>
    <button className="primary" disabled={busy || Boolean(why)} title={why} onClick={() => window.confirm(`${resume.text}?\n\nThe exchange goes in front, then the queue starts. Nothing is measured under another bar.`) && send('go_on')}>{resume.text}</button>
    {why && <small className="why">Not yet: {why.replace(/^Not safe to run: /, '')}</small>}
    <button className="quiet-link" disabled={busy} onClick={() => send('forget')}>Not any more</button>
    {problem && <small className="why bad" role="alert">{problem}</small>}
  </div>;
}

// On every page of the Control window while the sample exchanger moves the bars, and after a fault.
export default function ExchangeBanner({ status, navigate, staff }) {
  const view = status?.exchange, moving = view?.exchange, was = useRef(null), [after, setAfter] = useState(null), command = useExchangerCommand();
  useEffect(() => {
    if (moving) was.current = view;
    else if (was.current) {
      setAfter({ text: view?.safe?.text || 'The exchange is done.', at: Date.now() });
      was.current = null;
    }
  }, [Boolean(moving), moving?.stopped]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!after) return undefined;
    const timer = setTimeout(() => setAfter(null), 60000);
    return () => clearTimeout(timer);
  }, [after]);
  if (!view?.configured) return null;
  const { send, problem, busy } = command, resume = view.resume;
  if (!moving) {
    const level = view.safe?.level || (view.safe?.ok ? 'ok' : 'bad');
    return <>
      {after && <div className={`exchange-banner after ${level === 'ok' ? '' : level === 'info' ? 'info' : 'bad'}`} role="status"><span>{level === 'ok' ? after.text : view.safe.text}</span>
        <button className="quiet-link" onClick={() => setAfter(null)}>Hide</button></div>}
      {resume && <GoOn resume={resume} command={command} status={status} />}
    </>;
  }
  const photonOpen = status?.shutters?.photon === 'open';
  return <div className={`exchange-banner ${moving.stopped ? 'bad' : ''} ${moving.loud ? 'loud' : ''}`} role="alert" aria-label="Sample exchanger">
    <div className="exchange-title"><strong>{moving.title}</strong><button onClick={() => navigate('Sample exchanger')}>Show the exchanger</button></div>
    {!moving.stopped && <p>{moving.sentence}</p>}
    {!moving.stopped && !moving.held && <ExchangeProgress progress={moving.progress} back={moving.back} coming={moving.coming} />}
    {(moving.stopped || moving.held) && moving.report?.length > 0 && <Report lines={moving.report} />}
    <div className="setup-row">
      {!moving.stopped && (moving.held ? <button className="primary" disabled={busy} onClick={() => send('resume')}>Resume the exchanger</button>
        : <button disabled={busy} onClick={() => send('hold')}>Hold the exchanger</button>)}
      {!moving.stopped && <button className="risky" disabled={busy} onClick={() => window.confirm(STOP_QUESTION) && send('abort')}>Stop the exchanger…</button>}
      {moving.stopped && staff && <button className="primary" disabled={busy} onClick={() => window.confirm('Bring the arm home? Look first that nothing is in its way.') && send('recover')}>Recover: bring the arm home</button>}
      {photonOpen && <button disabled={busy} onClick={() => send(undefined, undefined, 'shutter', { action: 'close' })}>Close the photon shutter</button>}
    </div>
    <small>{moving.stopped ? (staff ? moving.may?.staff : moving.may?.user) : `${moving.owns} Moves of the stages and the arc, exposures and Start wait. The Pause and Stop of the queue below do not act on the arm: use the buttons here.`}</small>
    {problem && <small className="why bad" role="alert">{problem}</small>}
  </div>;
}
