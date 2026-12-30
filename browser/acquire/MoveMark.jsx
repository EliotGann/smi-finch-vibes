import React from 'react';

const RING = 14; // screen pixels: a second click inside the ring confirms the move

// Whether a click is on the spot that was clicked before. `scale` is screen pixels per image pixel.
export const sameSpot = (a, b) => Boolean(a && b && a.width === b.width && a.height === b.height
  && Math.hypot(a.x - b.x, a.y - b.y) * b.scale <= RING);

export function distance(value, units) {
  const um = units === 'mm' ? value * 1000 : value;
  return Math.abs(um) >= 1000 ? `${(um / 1000).toFixed(2)} mm` : `${um.toFixed(um % 1 ? 1 : 0)} µm`;
}

// Where the click was, the way to the beam, and what the next click does.
export default function MoveMark({ point, size: [w, h], ready }) {
  const right = point.x < w / 2, below = point.y < h / 4;
  return <g className="move-mark">
    <line x1={point.center[0]} y1={point.center[1]} x2={point.x} y2={point.y} />
    <circle cx={point.x} cy={point.y} style={{ r: `calc(${RING}px * var(--px))` }} />
    {ready && <text textAnchor={right ? 'start' : 'end'} style={{ transform: `translate(calc(${right ? 20 : -20}px * var(--px)), calc(${below ? 24 : -12}px * var(--px)))` }}
      x={point.x} y={point.y}>Click again to move here</text>}
  </g>;
}

// The same answer as the second click, for those who look for a button. Always as high, so that the image stays put.
export function MoveBar({ point, vertical, ready, move, cancel, problem, hint }) {
  return <div className="move-bar" role="status">
    {point && !problem && <>
      <span>Bring this spot into the beam: X {distance(point.dx, point.units)}, {vertical} {distance(point.dy, point.units)}</span>
      <button type="button" className="primary" disabled={!ready} onClick={move}>Move here</button>
      <button type="button" onClick={cancel}>Cancel</button>
    </>}
    {problem && <span>{problem}</span>}
    {!point && !problem && <span>{hint}</span>}
  </div>;
}
