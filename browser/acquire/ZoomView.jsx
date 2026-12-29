import React, { useEffect, useRef, useState } from 'react';
import { usePoll } from './app';

const LARGEST = 20;

// The magnified part comes from the camera at full resolution, laid over the image it belongs to.
function Detail({ camera, region: [x, y, width, height], size: [w, h] }) {
  const [url] = usePoll(`detail?${new URLSearchParams({ camera, x, y, width, height })}`, 300, true);
  return url && <img className="zoom-detail" src={url} alt="" draggable={false} style={{
    left: `${(100 * x) / w}%`, top: `${(100 * y) / h}%`, width: `${(100 * width) / w}%`, height: `${(100 * height) / h}%` }} />;
}

// Children are sized by layout, not a transform, so clicks and overlay lines need no correction.
export default function ZoomView({ camera, size, moving, children }) {
  const [view, setView] = useState({ zoom: 1, x: 0, y: 0 });
  const [region, setRegion] = useState(null), [width, setWidth] = useState(0);
  const frame = useRef(null), drag = useRef(null), dragged = useRef(false);
  const { zoom, x, y } = view, [w, h] = size;

  function zoomBy(factor, px = 0.5, py = 0.5) {
    setView(v => {
      const next = Math.max(1, Math.min(LARGEST, v.zoom * factor));
      return place(next, v.x + px / v.zoom - px / next, v.y + py / v.zoom - py / next);
    });
  }
  function place(z, left, top) {
    const inside = value => Math.max(0, Math.min(1 - 1 / z, value));
    return { zoom: z, x: inside(left), y: inside(top) };
  }
  useEffect(() => {
    const element = frame.current;
    const wheel = e => {
      e.preventDefault(); // React's own wheel listener cannot stop the page from scrolling
      const r = element.getBoundingClientRect();
      zoomBy(Math.exp(-Math.sign(e.deltaY) * 0.2), (e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height);
    };
    element.addEventListener('wheel', wheel, { passive: false });
    const resized = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    resized.observe(element);
    return () => {
      element.removeEventListener('wheel', wheel);
      resized.disconnect();
    };
  }, []);
  useEffect(() => {
    setRegion(null);
    if (zoom <= 1 || w < 2) return;
    const timer = setTimeout(() => {
      const left = Math.floor(x * w), top = Math.floor(y * h);
      setRegion([left, top, Math.min(w - left, Math.ceil(w / zoom) + 1), Math.min(h - top, Math.ceil(h / zoom) + 1)]);
    }, 200);
    return () => clearTimeout(timer);
  }, [zoom, x, y, w, h]);

  return <div>
    <div className={`zoom-view ${zoom > 1 ? 'zoomed' : ''}`} ref={frame} style={{ aspectRatio: `${w} / ${h}`, '--px': width ? w / width / zoom : 1 }}
      onPointerDown={e => {
        dragged.current = false;
        if (e.button === 0 && zoom > 1) drag.current = { px: e.clientX, py: e.clientY, x, y };
      }}
      onPointerMove={e => {
        const start = drag.current;
        if (!start || !e.buttons) return;
        const dx = e.clientX - start.px, dy = e.clientY - start.py;
        if (!dragged.current && Math.hypot(dx, dy) < 5) return;
        if (!dragged.current) {
          dragged.current = true;
          frame.current.setPointerCapture(e.pointerId);
        }
        const r = frame.current.getBoundingClientRect();
        setView(place(zoom, start.x - dx / r.width / zoom, start.y - dy / r.height / zoom));
      }}
      onPointerUp={() => { drag.current = null; }}
      onPointerCancel={() => { drag.current = null; }}
      onClickCapture={e => {
        if (!dragged.current) return;
        dragged.current = false; // the end of a drag is not a click on the sample
        e.stopPropagation();
      }}>
      <div className="scope-frame" style={{ width: `${100 * zoom}%`, left: `${-100 * x * zoom}%`, top: `${-100 * y * zoom}%` }}>
        {children[0]}
        {region && !moving && <Detail key={region.join()} {...{ camera, region, size }} />}
        {children[1]}
      </div>
    </div>
    <div className="zoom-tools" role="group" aria-label="Zoom">
      <button type="button" aria-label="Zoom out" disabled={zoom <= 1} onClick={() => zoomBy(1 / 1.5)}>−</button>
      <output>{zoom.toFixed(1)}×</output>
      <button type="button" aria-label="Zoom in" disabled={zoom >= LARGEST} onClick={() => zoomBy(1.5)}>+</button>
      <button type="button" disabled={zoom <= 1} onClick={() => setView({ zoom: 1, x: 0, y: 0 })}>Whole image</button>
      <small>Scroll to zoom, drag to move the view.</small>
    </div>
  </div>;
}
