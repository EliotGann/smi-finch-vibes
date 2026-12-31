import React from 'react';
import { hasPosition, version } from './sampleData';

// The bar sits the other way round: the names stay with their films, the positions change ends.
export function BarTurn({ holder, samples, many, act }) {
  if (!samples.length) return null;
  const placed = samples.filter(hasPosition).length, turned = Boolean(holder.layout?.reversed);
  return <>
    <button title="The bar was put in with its marked end the wrong way. The samples keep their names; worked-out positions change ends and need a look again"
      onClick={() => window.confirm(`Is ${holder.name} the other way round?\n\nThe samples keep their names. ${placed ? `The ${placed} positions change ends and need a look on the camera again.` : 'It has no positions yet, so nothing else changes.'}`)
        && act(() => many({ op: 'reverse', holder_id: holder.id }), `${holder.name} is now ${turned ? 'the right way round' : 'the other way round'}.`)}>This bar is the other way round…</button>
    {turned && <small role="status">Loaded the other way round.</small>}
  </>;
}

// A film that fell off: its slot stays empty, nothing is renumbered, and it is not measured.
export function Fallen({ sample, many, act }) {
  const gone = Boolean(sample.md.gone);
  return gone ? <button aria-label={`${sample.name} is back`} title="It is on the bar after all" onClick={() => act(() => many({ op: 'gone', samples: [version(sample)], gone: false }))}>back</button>
    : <button aria-label={`${sample.name} fell off`} title="It fell off or is missing: its slot stays empty, nothing is renumbered, and it is not measured"
      onClick={() => act(() => many({ op: 'gone', samples: [version(sample)] }), `${sample.name} is left out. Its slot stays empty.`)}>fell off</button>;
}
