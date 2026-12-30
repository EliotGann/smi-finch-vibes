import React from 'react';
import { apart } from './useBack';

const NAMES = { piezo_x: 'X', piezo_y: 'Y', piezo_z: 'Z', stage_x: 'Coarse stage X', stage_y: 'Coarse stage Y', stage_z: 'Coarse stage Z' };
const ago = (at) => { const m = Math.round((Date.now() - at) / 60000); return m < 1 ? 'just now' : m < 90 ? `${m} min ago` : `${Math.round(m / 60)} h ago`; };

// What changes by going back: the axes that differ from where the stage is now.
function words(pose, there) {
  const changed = Object.keys(NAMES).filter((k) => apart({ [k]: pose[k] }, { [k]: there?.[k] }));
  return changed.map((k) => `${NAMES[k]} ${Number(pose[k].toFixed(k.startsWith('piezo') ? 0 : 3))} ${k.startsWith('piezo') ? 'µm' : 'mm'}`).join(', ') || 'here';
}

export default function BackTo({ back, blocked }) {
  const { trail, there } = back;
  return <label className="back-to" title="The last places where the stage rested. Going back removes that place and the newer ones.">Back to
    <select aria-label="Back to an earlier position" value="" disabled={!trail.length || Boolean(blocked)} onChange={(e) => back.back(+e.target.value)}>
      <option value="">{trail.length ? 'Choose…' : 'No earlier place yet'}</option>
      {trail.map((e, i) => <option key={e.at} value={i}>{words(e.pose, there)} · {ago(e.at)}</option>)}
    </select></label>;
}
