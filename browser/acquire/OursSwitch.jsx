import React, { useState } from 'react';
import { setOurs, useOurs } from './owner';

// Who we are, and a switch that shows only our samples. It remembers the choice in this browser.
export function OursSwitch() {
  const ours = useOurs(), [typing, setTyping] = useState(null);
  return <div className="ours-switch actions" role="group" aria-label="Who we are">
    <label>We are <input aria-label="Our group or name" maxLength={128} placeholder="group or person" value={typing ?? ours.name} onChange={(e) => setTyping(e.target.value)}
      onBlur={() => { if (typing !== null) setOurs({ name: typing }); setTyping(null); }} onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()} /></label>
    <label className="check" title={ours.name ? 'Hides the samples and bars of other groups' : 'Type who you are first'}>
      <input type="checkbox" disabled={!ours.name} checked={ours.only && Boolean(ours.name)} onChange={(e) => setOurs({ only: e.target.checked })} /> Only ours</label>
    <small>It hides the samples of others and asks before they are changed. It protects against accidents, not against people.</small>
  </div>;
}

// A bar's owner, and the samples on it with it. A name typed here is for the bar and its samples.
export function BarOwner({ holder, many, act }) {
  const [name, setName] = useState(null);
  return name === null ? <button title="Whose samples are on this bar: a group or a person" onClick={() => setName(holder.owner || '')}>{holder.owner ? `Whose: ${holder.owner}` : 'Whose…'}</button>
    : <form onSubmit={(e) => {
      e.preventDefault();
      act(() => many({ op: 'whose', holder_id: holder.id, owner: name }), name ? `${holder.name} and its samples are ${name}’s.` : `${holder.name} belongs to nobody now.`).then(() => setName(null));
    }}><input aria-label={`Whose is ${holder.name}`} maxLength={128} value={name} onChange={(e) => setName(e.target.value)} /><button>Save</button></form>;
}
