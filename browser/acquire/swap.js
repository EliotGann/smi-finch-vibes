import { version } from './sampleData';

// Two samples that were placed the wrong way round trade positions, so that nothing has to be typed.
export function swapPositions(pair, act, edit) {
  const [a, b] = pair;
  if (!b || a.holder_id !== b.holder_id || !a.holder_id) return act(async () => { throw new Error('Only two samples of the same holder can trade places.'); });
  if (!window.confirm(`Swap the positions of ${a.name} and ${b.name}? Each goes to where the other was. The old positions are kept in their history.`)) return undefined;
  return act(() => edit({ op: 'swap', samples: [version(a), version(b)] }), `${a.name} and ${b.name} traded places.`);
}
