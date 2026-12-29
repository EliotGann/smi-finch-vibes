import React from 'react';
import { hasPosition, poseOf } from './sampleData';
import { project } from './scanGeometry';

// Drawn at the stage position of the frame on screen, so each mark stays on its sample as the image moves.
export default function SampleMarks({ samples, scope, size: [w, h], target, chosen, mounted, draft }) {
  const near = ([x, y]) => x > -w * 0.1 && x < w * 1.1 && y > -h * 0.1 && y < h * 1.1;
  const at = (pose) => project(scope, [pose.piezo_x, pose.piezo_y], [pose.stage_x, pose.stage_y]);
  return <>
    {samples.filter(hasPosition).map((s) => {
      const pose = poseOf(s), p = at(pose);
      if (!p || !near(p)) return null;
      const picked = chosen.includes(s.id), dz = pose.piezo_z - scope.pose.piezo_z;
      return <g key={s.id} transform={`translate(${p})`}
        className={`sample-mark ${picked ? 'picked' : ''} ${s.id === target ? 'target' : ''} ${s.holder_id === mounted ? '' : 'away'}`}>
        <circle className="spot" />
        <text dx=".7em" dy=".35em">{s.name}{picked && Math.abs(dz) > 1 ? ` · ΔZ ${dz.toFixed(0)} µm` : ''}</text>
      </g>;
    })}
    {draft && (() => {
      const p = draft.pose ? at(draft.pose) : draft.pixel;
      return p && <g className="sample-mark target" transform={`translate(${p})`}><circle className="spot" /></g>;
    })()}
  </>;
}
