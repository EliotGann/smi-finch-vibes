import React, { useRef, useState } from 'react';
import AddSample from './AddSample';
import { hasPosition } from './sampleData';

const HELP = { bar: 'Clicks go to finding the bar: corner A, corner B, and the sample to look at', move: 'A click shows how far that spot is from the beam; click again to bring it into the beam', add: 'Shift+click saves a sample at that spot', scan: 'The next click is the centre of the scan' };

// What a click in the picture does, all choices in sight. Shift+click adds a sample whatever is chosen.
export function ImageTool({ tool, setTool, picking, bar }) {
  return <div className="image-tool" role="group" aria-label="What a click does">
    {[['move', 'Move to a spot'], ['add', 'Add or place samples'], ...(picking ? [['scan', 'Centre of the scan']] : []), ...(bar ? [['bar', 'Click the corners']] : [])].map(([key, text]) =>
      <button key={key} type="button" aria-pressed={tool === key} title={HELP[key]} onClick={() => setTool(key)}>{text}</button>)}
  </div>;
}

// Saves the clicked spot, for the next listed sample or as a new one, from either camera.
export function useSpots({ request, state, bookmarks, placing, cancelMove }) {
  const [adding, setAdding] = useState(null), [notice, setNotice] = useState('');
  const typed = useRef(null);
  const { holders = [], mounted } = bookmarks;
  async function addSample(spec, position) {
    const pose = await position;
    await bookmarks.edit({ op: 'add', ...spec, pose });
  }
  function save(p, at, camera) {
    cancelMove();
    if (!state?.bookmarks_enabled) {
      setNotice('Start Finch with --bookmarks to save samples.');
      return;
    }
    setNotice('');
    const position = request('click-position?' + new URLSearchParams({ x: p.x, y: p.y, width: p.width, height: p.height, camera })).then((r) => r.json());
    position.catch(() => {}); // shown where it is awaited
    if (placing.target) {
      placing.place(position);
      return;
    }
    if (adding && typed.current) {
      const { spec, position: earlier } = { spec: typed.current, position: adding.position };
      addSample(spec, earlier).catch((err) => setNotice(`${spec.name} was not saved. ${err.message}`));
    }
    const id = (adding?.id || 0) + 1;
    setAdding({ id, at, position, camera, pixel: [p.x, p.y] });
    position.then((pose) => setAdding((now) => (now?.id === id ? { ...now, pose } : now)), () => {});
  }
  const form = adding && <AddSample key={adding.id} at={adding.at} position={adding.position} holders={holders} mounted={mounted}
    holder={mounted} listed={(bookmarks.samples || []).filter((s) => !hasPosition(s))} typed={typed} save={addSample} close={() => setAdding(null)} />;
  return { adding, save, form, notice };
}
