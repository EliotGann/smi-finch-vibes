import React, { useState } from 'react';
import { openRun } from '../windows';
import { details } from './sampleData';

// The same runs as the %snaps, %snapw and %snapsw console commands.
export default function QuickShot({ caps, ready, command, sample, take }) {
  const [label, setLabel] = useState(false);
  const shot = ['count', 'camera_snapshot'].includes(command?.plan) ? command : null;
  return <section className="quick-shot" aria-label="Quick shot">
    <h3>Quick shot</h3>
    <div>{[['saxs', 'SAXS', ['pil2M']], ['waxs', 'WAXS', ['pil900KW']], ['both', 'Both', ['pil2M', 'pil900KW']], ['cameras', 'Cameras', []]].map(([key, text, devices]) =>
      <button key={key} aria-label={`Quick shot ${text}`}
        disabled={!ready || !caps?.plans.includes(key === 'cameras' ? 'camera_snapshot' : 'count') || devices.some(d => !caps.devices.includes(d))}
        onClick={() => take({ detectors: key, sample: label && sample
          ? { id: sample.id, name: sample.name, holder_id: sample.holder_id, project: sample.md.project_name || '', metadata: details(sample) } : null })}>{text}</button>)}</div>
    {sample?.holder_id && <label><input type="checkbox" checked={label} onChange={e => setLabel(e.target.checked)} /> Record as {sample.name}</label>}
    <small>One saved image with the present exposure time. Does not open the shutter. Cameras saves both camera pictures.</small>
    {shot && <p role="status">{shot.state === 'accepted' ? 'Taking the image…' : `${shot.state} ${shot.outcome || ''} ${shot.message || ''}`}
      {shot.run_uids?.map(uid => <button key={uid} onClick={() => openRun(uid)}>Open in Analysis</button>)}</p>}
  </section>;
}
