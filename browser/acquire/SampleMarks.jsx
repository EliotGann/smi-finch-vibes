import React from 'react';
import { hasPosition, poseOf } from './sampleData';
import { depth } from './scanGeometry';

const NEAR = 20; // µm: closer than this is in the plane of the beam
export const far = (um) => (Math.abs(um) >= 1000 ? `${(Math.abs(um) / 1000).toFixed(1)} mm` : `${Math.abs(um).toFixed(0)} µm`);

// Up when the stage has to go up in that axis to bring the sample to the beam. Longer for farther, from 20 µm to 10 mm.
function Arrow({ um }) {
  if (um == null || Math.abs(um) < NEAR) return null;
  const length = 16 + 8 * Math.min(2.7, Math.log10(Math.abs(um) / NEAR)), up = um > 0 ? -1 : 1;
  const px = (n) => `calc(${n}px * var(--px))`;
  return <g className="depth" style={{ transform: `translate(${px(-20)}, 0px)` }}>
    <g style={{ transform: 'scale(var(--px))' }}><path d={`M0 ${(-up * length) / 2}V${(up * length) / 2}m-6 ${-up * 7}l6 ${up * 7}l6 ${-up * 7}`} /></g>
  </g>;
}

// Drawn at the stage position of the frame on screen, so each mark stays on its sample as the image moves. `at` turns a
// stage position into pixels of this camera; `axis` is the one it cannot show: Z on axis, Y from above.
export default function SampleMarks({ samples, at, now, axis, size: [w, h], target, chosen, mounted, draft }) {
  const near = ([x, y]) => x > -w * 0.1 && x < w * 1.1 && y > -h * 0.1 && y < h * 1.1;
  return <>
    {samples.filter((s) => hasPosition(s) && (!mounted || s.holder_id === mounted)).map((s) => {
      const pose = poseOf(s), p = at(pose);
      if (!p || !near(p)) return null;
      const picked = chosen.includes(s.id), um = depth(now, pose, axis);
      return <g key={s.id} transform={`translate(${p})`}
        className={`sample-mark ${picked ? 'picked' : ''} ${s.id === target ? 'target' : ''} ${s.md?.to_confirm ? 'unsure' : ''}`}>
        <circle className="spot" />
        <Arrow um={um} />
        <text dx=".7em" dy=".35em">{s.name}{picked && um != null && Math.abs(um) >= NEAR ? ` · ${axis.toUpperCase()} ${um > 0 ? '+' : '−'}${far(um)}` : ''}</text>
      </g>;
    })}
    {draft && (() => {
      const p = draft.pose ? at(draft.pose) : draft.pixel;
      return p && <g className="sample-mark target" transform={`translate(${p})`}><circle className="spot" /></g>;
    })()}
  </>;
}
