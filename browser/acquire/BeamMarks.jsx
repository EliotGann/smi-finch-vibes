import React, { useState } from 'react';

// The marks are the camera's overlays, shared with Phoebus. Nothing is kept in Finch.
export default function BeamMarks({ top, marks = [], change, notice, staff }) {
  const [picked, setPicked] = useState(4), [step, setStep] = useState('5');
  const shown = marks.filter(m => m.shown);
  const mark = top ? marks.find(m => m.n === picked) : shown.length === 1 ? shown[0] : null;
  const amount = Number(step), valid = Number.isInteger(amount) && amount > 0;
  const label = m => (top ? { 1: 'Beam path', 4: 'Beam centre' }[m.n] : m.name);
  const nudge = (text, name, body) => <button disabled={!valid} aria-label={name}
    onClick={() => change({ n: mark.n, ...body })}>{text}</button>;
  return <section className="beam-marks" aria-label="Beam mark">
    <h3 title="A mark on the camera picture where the X-ray beam hits. A click moves the sample to it">Beam mark</h3>
    <div className="mark-choice">{marks.map(m => <button key={m.n} aria-pressed={top ? m.n === picked : m.shown}
      title={top ? 'Choose which mark to adjust' : 'Use this overlay as the beam position, here and in Phoebus'}
      onClick={() => (top ? setPicked(m.n) : change({ n: m.n, show: true }))}>{label(m)}</button>)}</div>
    {!marks.length && <small>The camera overlays cannot be read.</small>}
    {!top && marks.length > 0 && !mark && <p role="alert">Choose one beam mark. Clicking to move needs it.</p>}
    {mark && staff && <details>
      <summary>Adjust {label(mark)}</summary>
      <label>Step (camera pixels) <input type="number" min="1" value={step} onChange={e => setStep(e.target.value)} /></label>
      <div className="mark-adjust">
        {nudge('←', 'Beam mark left', { move: [-amount, 0] })}
        {nudge('→', 'Beam mark right', { move: [amount, 0] })}
        {nudge('↑', 'Beam mark up', { move: [0, -amount] })}
        {nudge('↓', 'Beam mark down', { move: [0, amount] })}
        <span>Width {mark.pixels[0]}</span>
        {nudge('−', 'Beam mark narrower', { grow: [-amount, 0] })}
        {nudge('+', 'Beam mark wider', { grow: [amount, 0] })}
        <span>Height {mark.pixels[1]}</span>
        {nudge('−', 'Beam mark shorter', { grow: [0, -amount] })}
        {nudge('+', 'Beam mark taller', { grow: [0, amount] })}
      </div>
      <small>This changes the shared camera region for everyone.</small>
    </details>}
    {notice && <small role="status">{notice}</small>}
  </section>;
}
