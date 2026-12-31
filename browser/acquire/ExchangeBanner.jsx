import React, { useEffect, useRef, useState } from 'react';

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

// On every page of the Control window while the sample exchanger moves the bars, and after a fault.
export default function ExchangeBanner({ status, navigate }) {
  const view = status?.exchange, moving = view?.exchange, was = useRef(null), [after, setAfter] = useState(null);
  useEffect(() => {
    if (moving) was.current = moving.stopped ? null : view;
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
  if (!moving) return after ? <div className={`exchange-banner after ${view.safe?.ok ? '' : 'bad'}`} role="status"><span>{view.safe?.ok === false ? view.safe.text : after.text}</span>
    <button className="quiet-link" onClick={() => setAfter(null)}>Hide</button></div> : null;
  return <div className={`exchange-banner ${moving.stopped ? 'bad' : ''}`} role="alert" aria-label="Sample exchanger">
    <div className="exchange-title"><strong>{moving.title}</strong><button onClick={() => navigate('Sample exchanger')}>Show the exchanger</button></div>
    <p>{moving.sentence}</p>
    {!moving.stopped && <ExchangeProgress progress={moving.progress} back={moving.back} coming={moving.coming} />}
    {moving.stopped && moving.known && <p>{moving.known}. Ask staff.</p>}
    <small>{moving.owns} Moves of the stages and the arc, exposures and Start wait until then.</small>
  </div>;
}
