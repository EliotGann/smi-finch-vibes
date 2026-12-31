import React from 'react';

// Alignments stay while a holder is taken off and put back. This says that they no longer hold: samples were moved on it, or the stage was changed.
export default function Realign({ holder, samples, edit, act }) {
  const aligned = samples.filter((s) => s.aligned?.ok).length;
  if (!aligned) return null;
  return <button title={`${aligned} of ${samples.length} samples are aligned. Say so when samples were moved on the holder, or the fine stage was taken apart`}
    onClick={() => window.confirm(`Does ${holder.name} need a new alignment?\n\nThe alignments of ${aligned} ${aligned === 1 ? 'sample' : 'samples'} no longer count. Their positions stay. Nothing moves.`)
      && act(() => edit({ op: 'realign', holder_id: holder.id }))}>Needs new alignment ({aligned})…</button>;
}
