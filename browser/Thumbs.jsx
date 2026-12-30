import React, { useEffect, useRef, useState } from 'react';
import { palettes } from './contrast';
import { request } from './ui';
import { known } from './scans';
import Visible from './Visible';

const FIELDS = [['SAXS', 'pil2M', 'pil2M_image'], ['WAXS', 'pil900KW', 'pil900KW_image']];
const seen = new Map(); // a picture asked for once is kept while this page is open

const colors = (() => {
  const stops = palettes.Viridis.map(([, hex]) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)));
  return Array.from({ length: 256 }, (_, v) => {
    const at = (v / 255) * (stops.length - 1), i = Math.min(stops.length - 2, Math.floor(at));
    return stops[i].map((c, j) => Math.round(c + (stops[i + 1][j] - c) * (at - i)));
  });
})();

function Thumb({ uid, field, open }) {
  const canvas = useRef(null), [state, setState] = useState(seen.get(uid + field) || {});
  useEffect(() => {
    if (state.z || state.error) return;
    let alive = true;
    request('thumb', { uid, stream: 'primary', field })
      .then((r) => { seen.set(uid + field, r); if (alive) setState(r); })
      .catch((e) => { if (alive) setState({ error: e.message }); });
    return () => { alive = false; };
  }, []);
  useEffect(() => {
    if (!state.z || !canvas.current) return;
    const h = state.z.length, w = state.z[0].length, image = new ImageData(w, h);
    state.z.forEach((row, j) => row.forEach((v, i) => {
      const at = 4 * (j * w + i), grey = v == null;
      image.data.set(grey ? [140, 140, 140, 255] : [...colors[v], 255], at);
    }));
    canvas.current.width = w;
    canvas.current.height = h;
    canvas.current.getContext('2d').putImageData(image, 0, 0);
  }, [state.z]);
  const row = known.get(uid);
  return <button className="thumb" title={`#${row?.scan_id}: first image`} onClick={() => open([uid])}>
    {state.error ? <span>none</span> : state.z ? <canvas ref={canvas} aria-label={`#${row?.scan_id}`} /> : <span>…</span>}
    <small>#{row?.scan_id}</small>
  </button>;
}

// The first image of the newest scans of a sample, one row for each detector. A picture is read when it comes near the screen.
export default function Thumbs({ uids, open }) {
  return <div className="thumbs">
    {FIELDS.map(([name, detector, field]) => {
      const mine = uids.filter((u) => String(known.get(u)?.detectors).split(', ').includes(detector));
      return mine.length > 0 && <div key={name}>
        <b>{name}</b>
        <div className="thumb-strip">{mine.map((uid) => <Visible key={uid} fallback={<span className="thumb"><small>…</small></span>}><Thumb uid={uid} field={field} open={open} /></Visible>)}</div>
      </div>;
    })}
  </div>;
}
