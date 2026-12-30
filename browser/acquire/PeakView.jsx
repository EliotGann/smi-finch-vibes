import React, { useEffect, useRef, useState } from 'react';
import { age, candidates, compact, LINES, READINGS, show, spanOf, tick, ticks } from './alignTools';

const HEIGHT = 270, M = { l: 62, r: 14, t: 10, b: 38 };

function PeakPlot({ shown, marks, now, target, unit, pick }) {
  const box = useRef(null), [width, setWidth] = useState(640), [hover, setHover] = useState(null);
  useEffect(() => {
    const watcher = new ResizeObserver(() => box.current && setWidth(Math.max(280, box.current.clientWidth)));
    watcher.observe(box.current);
    return () => watcher.disconnect();
  }, []);
  const points = shown.x.map((x, i) => [x, shown.y[i], shown.yerr?.[i] || 0]).filter(([x, y]) => x != null && y != null);
  const fit = (shown.fit_x || []).map((x, i) => [x, shown.fit_y?.[i]]).filter(([x, y]) => x != null && y != null);
  const xs = [...points.map((p) => p[0])], ys = [...points.flatMap(([, y, e]) => [y - e, y + e]), ...fit.map((p) => p[1])];
  const [x0, x1] = [Math.min(...xs), Math.max(...xs)], pad = (x1 - x0) * 0.03 || 1;
  const [y0, y1] = [Math.min(...ys), Math.max(...ys)], ypad = (y1 - y0) * 0.08 || 1;
  const lo = x0 - pad, hi = x1 + pad, bottom = y0 - ypad, top = y1 + ypad;
  const px = (x) => M.l + ((x - lo) / (hi - lo)) * (width - M.l - M.r), py = (y) => M.t + (1 - (y - bottom) / (top - bottom)) * (HEIGHT - M.t - M.b);
  const [xt, xstep] = ticks(lo, hi, Math.max(2, Math.floor(width / 110))), [yt, ystep] = ticks(bottom, top, 4);
  const at = (e) => {
    const r = e.currentTarget.getBoundingClientRect(), x = lo + ((e.clientX - r.left - M.l) / (width - M.l - M.r)) * (hi - lo);
    return x >= lo && x <= hi ? x : null;
  };
  const line = (x, key, label) => x != null && x >= lo && x <= hi && <line key={label || key} x1={px(x)} x2={px(x)} y1={M.t} y2={HEIGHT - M.b}
    stroke={LINES[key][0]} strokeDasharray={LINES[key][1]} strokeWidth={key === 'target' ? 3 : 2} />;
  return <div ref={box} className="peak-plot">
    <svg width={width} height={HEIGHT} role="img" aria-label={`Scan result: ${shown.detector} against ${shown.motor}. Click a position to choose it.`}
      onMouseMove={(e) => setHover(at(e))} onMouseLeave={() => setHover(null)} onClick={(e) => { const x = at(e); if (x != null) pick(x); }}>
      <rect x={M.l} y={M.t} width={width - M.l - M.r} height={HEIGHT - M.t - M.b} fill="white" stroke="#c0c0c0" />
      {yt.map((v) => <g key={`y${v}`}><line x1={M.l} x2={width - M.r} y1={py(v)} y2={py(v)} stroke="#e4e8ea" />
        <text x={M.l - 6} y={py(v) + 4} textAnchor="end">{compact(v)}</text></g>)}
      {xt.map((v) => <g key={`x${v}`}><line x1={px(v)} x2={px(v)} y1={M.t} y2={HEIGHT - M.b} stroke="#e4e8ea" />
        <text x={px(v)} y={HEIGHT - M.b + 16} textAnchor="middle">{tick(v, xstep)}</text></g>)}
      <text x={(M.l + width - M.r) / 2} y={HEIGHT - 4} textAnchor="middle">{unit ? `Position (${unit})` : 'Position'}</text>
      {fit.length > 1 && <polyline points={fit.map(([x, y]) => `${px(x)},${py(y)}`).join(' ')} fill="none" stroke="#b83c2e" strokeWidth="2.5" opacity=".7" />}
      <polyline points={points.map(([x, y]) => `${px(x)},${py(y)}`).join(' ')} fill="none" stroke="#2574b3" strokeWidth="1" opacity=".4" />
      {points.map(([x, y, e], i) => <g key={i}>
        {e > 0 && <line x1={px(x)} x2={px(x)} y1={py(y - e)} y2={py(y + e)} stroke="#2574b3" opacity=".5" />}
        <circle cx={px(x)} cy={py(y)} r="3.5" fill="#2574b3" /></g>)}
      {marks.map((c) => line(c.value, c.key))}
      {line(now, 'now', 'now')}
      {line(target?.value, 'target')}
      {hover != null && <g pointerEvents="none"><line x1={px(hover)} x2={px(hover)} y1={M.t} y2={HEIGHT - M.b} stroke="#858889" />
        <text x={px(hover) + (px(hover) > width / 2 ? -6 : 6)} y={M.t + 14} textAnchor={px(hover) > width / 2 ? 'end' : 'start'} className="hover-x">
          {show(hover, hi - lo)}{unit && ` ${unit}`}</text></g>}
    </svg>
  </div>;
}

function Legend({ keys }) {
  return <span className="peak-legend" aria-hidden="true">{keys.map(([key, text]) => <span key={key}>
    <svg width="26" height="8"><line x1="0" x2="26" y1="4" y2="4" stroke={LINES[key][0]} strokeDasharray={LINES[key][1]} strokeWidth="2.5" /></svg> {text}</span>)}</span>;
}

// The analysis of the last scan, as the worker published it, with the positions it found and the means to go there.
export default function PeakView({ info, error, name, unit, now, whyMove, whyScan, move, scanFrom }) {
  const shown = info?.result, [target, setTarget] = useState(null);
  useEffect(() => setTarget(null), [shown?.uid]);
  if (!shown) return <section className="peak-view" aria-label="Last scan"><h3>Last scan</h3>
    <p role="status">{error ? `The result cannot be read: ${error}` : 'No result to show. The analysis of a scan appears here when the beamline has published one, and stays until the next. Nothing has been published so far.'}</p></section>;
  const marks = candidates(shown), distance = target && Number.isFinite(now) ? target.value - now : null, span = spanOf(shown);
  const round = (v) => +v.toFixed(Math.max(0, 4 - Math.floor(Math.log10(span || 1))));
  const label = target?.of || 'this position';
  const fitted = shown.fit_ok ? `Fitted: ${shown.model}${shown.r_squared != null ? `, R² ${shown.r_squared.toFixed(3)}` : ''}.` : `Not fitted${shown.message ? `: ${shown.message}` : ''}.`;
  return <section className="peak-view" aria-label="Last scan">
    <h3>Last scan{shown.live && ` · still running, ${shown.points ?? '?'} points so far`}</h3>
    <p className="peak-title"><strong>{shown.scan_id != null && `Scan ${shown.scan_id} · `}{name || shown.motor} read by {READINGS[shown.detector] || shown.detector}</strong>
      {shown.updated && <span> · {age(shown.updated)}</span>}{shown.sample_name && <span> · {shown.sample_name}</span>}</p>
    <div className="choices" role="group" aria-label="Positions found">{marks.map((c) => <button key={c.key} type="button" className="found" aria-pressed={target?.key === c.key}
      disabled={c.value == null || !!c.why} title={c.why || undefined} onClick={() => setTarget({ ...c, value: round(c.value) })}>
      <svg width="8" height="1.1em" aria-hidden="true"><line x1="4" x2="4" y1="0" y2="100%" stroke={LINES[c.key][0]} strokeDasharray={LINES[c.key][1]} strokeWidth="3" /></svg>
      {c.label} {c.value != null && !c.why && <span>{show(c.value, span)}</span>}</button>)}</div>
    <PeakPlot key={shown.uid} {...{ shown, marks: marks.filter((c) => !c.why), now, target, unit }} pick={(value) => setTarget({ key: 'click', of: 'this position', value: round(value) })} />
    <Legend keys={[['cen', shown.kind === 'edge' ? 'edge' : 'centre'], ['peak', 'peak'], ['com', 'centre of mass'], ['left_base', 'left and right edge'],
      ['now', 'where it is now'], ['target', 'chosen']]} />
    <p>{shown.kind === 'edge' ? 'An edge' : 'A peak'}{shown.fwhm != null && `, width ${show(shown.fwhm, span)} ${unit}`}{shown.cen_err != null && `, ±${+shown.cen_err.toPrecision(1)}`}. {fitted}
      {shown.slope && ' The picture shows how fast the reading changes.'}</p>
    <div className="move-bar" role="status">
      {target ? <>
        <span>{name || 'The motor'} to {show(target.value, span)} {unit}{distance != null && ` (${show(distance, span, true)} ${unit} from where it is)`}</span>
        <button type="button" className="primary" disabled={!!whyMove} title={whyMove || undefined} onClick={() => move(target.value).then((ok) => ok && setTarget(null))}>Move to {label}</button>
        <button type="button" disabled={!!whyScan} title={whyScan || undefined} onClick={() => scanFrom(target.value)}>Scan again from here</button>
        <button type="button" onClick={() => setTarget(null)}>Cancel</button>
      </> : <span>Click in the picture or press a button above to choose a position. Nothing moves until you press Move.</span>}
    </div>
    {target && (whyMove || whyScan) && <small role="status">{whyMove || whyScan}</small>}
  </section>;
}
