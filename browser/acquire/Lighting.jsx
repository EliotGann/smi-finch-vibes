import React, { useRef, useState } from 'react';

const LOW = 0.0001, HIGH = 2;
const clamp = value => Math.max(LOW, Math.min(HIGH, value));

export default function Lighting({ camera, readback, blocker, send }) {
  const [text, setText] = useState('');
  const changed = useRef(false);
  const requested = Number(text) || readback;
  const problem = blocker || (readback == null ? 'Exposure readback unavailable' : '');
  const release = e => {
    if (!changed.current) return;
    changed.current = false;
    if (!problem) send(Number((10 ** Number(e.currentTarget.value)).toFixed(6)));
  };
  return <form className="lighting" aria-label={`${camera} lighting`} onSubmit={e => {
    e.preventDefault();
    if (!problem && Number(text) >= LOW && Number(text) <= HIGH) send(Number(text));
  }}>
    <label>{camera} lighting
      <input type="range" min={Math.log10(LOW)} max={Math.log10(HIGH)} step="0.001" disabled={Boolean(problem)}
        aria-label={`${camera} lighting`} value={Math.log10(clamp(requested || LOW))}
        aria-valuetext={`${requested ?? 'unknown'} seconds`}
        onChange={e => {
          changed.current = true;
          setText(String(Number((10 ** Number(e.target.value)).toFixed(6))));
        }}
        onPointerUp={release} onKeyUp={release} onBlur={release}
        onPointerCancel={() => { changed.current = false; setText(''); }} />
    </label>
    <input type="number" min={LOW} max={HIGH} step="any" value={text} placeholder="Seconds"
      aria-label={`${camera} exposure (s)`} onChange={e => setText(e.target.value)} />
    <button disabled={Boolean(problem) || !(Number(text) >= LOW && Number(text) <= HIGH)}>Set</button>
    <small>Now {readback ?? '—'} s{problem && ` · ${problem}`}</small>
  </form>;
}
