import React, { useEffect, useMemo, useRef, useState } from 'react';
import { download, ErrorText, Plot, Select, useData } from './ui';
import {
  ChevronLeft,
  ChevronRight,
  MousePointer2,
  Minus,
  MoveVertical,
  Slash,
  Maximize,
} from 'lucide-react';
import { Contrast, palettes } from './contrast';
import { GestureCanvas } from './ImageMeasurements';
import { colorValues, cursorOverlay, HINT, MASKED } from './imageView';
import { mapPointer } from './mapPointer';

// Keep the slider mounted during a frame request. Label and sample the displayed
// frame until its replacement arrives; never mix different products or runs.
export function useFrameData(action, selection, frame, revision) {
  const key = JSON.stringify([action, selection, revision]);
  const [previous, remember] = useState(null);
  const frameKey = JSON.stringify(frame);
  const [target, seek] = useState({ key, frame });
  useEffect(() => {
    if (target.key === key && JSON.stringify(target.frame) === frameKey) return;
    const timer = setTimeout(() => seek({ key, frame }), 110);
    return () => clearTimeout(timer);
  }, [key, frameKey, target]);
  const requested = target.key === key ? target.frame : frame;
  const response = useData(action, { ...selection, ...requested }, revision);
  const result = response.result;
  useEffect(() => {
    if (result) remember({ key, result, requested });
  }, [key, result]);
  const held = !result && response.loading && previous?.key === key;
  return {
    ...response,
    result: held ? previous.result : result,
    displayed: held ? previous.requested : requested,
    loading: response.loading || JSON.stringify(frame) !== JSON.stringify(requested),
  };
}

export function FrameStrip({
  count,
  value,
  set,
  merged = true,
  label = 'Frame',
  text = '',
}) {
  if (!count) return null;
  const min = merged ? -1 : 0;
  return (
    <div className="frame-strip">
      <strong>{label}</strong>
      {merged && (
        <button aria-pressed={value === -1} onClick={() => set(-1)}>
          Merged
        </button>
      )}
      <button aria-label="Previous frame" disabled={value <= min} onClick={() => set(value - 1)}>
        <ChevronLeft size={16} />
      </button>
      <input
        type="range"
        aria-label="Frame slider"
        min={min}
        max={count - 1}
        value={value}
        onChange={(e) => set(+e.target.value)}
      />
      <button aria-label="Next frame" disabled={value >= count - 1} onClick={() => set(value + 1)}>
        <ChevronRight size={16} />
      </button>
      <input
        type="number"
        aria-label="Frame index"
        min="0"
        max={count - 1}
        placeholder="All"
        value={value < 0 ? '' : value}
        onChange={(e) => {
          if (e.target.value !== '' && e.target.validity.valid) set(+e.target.value);
        }}
      />
      <span>/ {count - 1}</span>
      {text && <span className="frame-text" role="status">{text}</span>}
    </div>
  );
}

const tools = [
  ['Inspect', MousePointer2],
  ['Horizontal', Minus],
  ['Vertical', MoveVertical],
  ['Straight line', Slash],
];
const short = (v) => Number(v.toPrecision(5));

function ProfilePlot({ result, axis, label, description }) {
  const [log, setLog] = useState(false);
  const [pins, setPins] = useState([]);
  if (!result)
    return (
      <div className="profile-plot" role="status">
        Updating profile…
      </div>
    );
  const series = { x: result.x, y: result.y, customdata: result.coordinates, name: description };
  function csv() {
    const rows = result.coordinates.map(([x, y], i) => [result.x[i], x, y, result.y[i]].join(','));
    download(
      new Blob([['position,x,y,mean', ...rows].join('\n')], { type: 'text/csv' }),
      'line-cut.csv',
    );
  }
  return (
    <div className="profile-plot">
      <div className="actions">
        <strong>Intensity profile</strong>
        <span>{description}</span>
        <label>
          <input type="checkbox" checked={log} onChange={(e) => setLog(e.target.checked)} />
          Log intensity
        </label>
        <button disabled={pins.length >= 8} onClick={() => setPins([...pins, series])}>
          Pin curve
        </button>
        {pins.length > 0 && <button onClick={() => setPins([])}>Clear pins</button>}
        <button onClick={csv}>Save CSV</button>
      </div>
      <Plot
        traces={[...pins, series].map((s, i) => ({
          ...s,
          type: 'scatter',
          mode: s.x.length === 1 ? 'markers' : 'lines',
          line: i === pins.length ? { color: '#105c78', width: 2.5 } : { width: 1.5 },
          hovertemplate: 'x: %{customdata[0]}<br>y: %{customdata[1]}<br>Mean: %{y}<extra></extra>',
        }))}
        layout={{
          height: 285,
          showlegend: !!pins.length,
          legend: { orientation: 'h' },
          xaxis: { title: { text: axis } },
          yaxis: { type: log ? 'log' : 'linear', title: { text: label }, automargin: true },
        }}
      />
    </div>
  );
}

// The outer edges of the first and last bins.
function edges(centers) {
  if (centers.length < 2) return [centers[0] - 0.5, centers[0] + 0.5];
  const first = (centers[1] - centers[0]) / 2, last = (centers.at(-1) - centers.at(-2)) / 2;
  return [centers[0] - first, centers.at(-1) + last];
}

export default function ProcessedMap({
  x,
  y,
  z,
  title,
  xlabel,
  ylabel,
  source,
  frames,
  onBand,
  rangeTool,
  valueLabel = 'Mean intensity',
  layout = {},
}) {
  const [palette, setPalette] = useState('Viridis');
  const [log, setLog] = useState(true);
  const [tool, setTool] = useState('Inspect');
  const [width, setWidth] = useState(1);
  const [line, setLine] = useState(null);
  const [band, setBand] = useState(false);
  const [drag, setDrag] = useState(null);
  const origin = useRef(null);
  const viewer = useRef(null);
  const [view, setView] = useState(null), [cursor, setCursor] = useState(null);
  const [locked, setLocked] = useState(null);
  const horizontal = tool === 'Horizontal';
  const aligned = horizontal || tool === 'Vertical';
  const cross = horizontal ? y : x;
  const position = line && (horizontal ? (line[1] + line[3]) / 2 : (line[0] + line[2]) / 2);
  function place(v, mode = tool) {
    setBand(false);
    setLine(mode === 'Horizontal' ? [x[0], v, x.at(-1), v] : [v, y[0], v, y.at(-1)]);
  }
  function changeTool(mode) {
    setTool(mode);
    setDrag(null);
    setBand(false);
    if (mode === 'Horizontal') place(y[Math.floor(y.length / 2)], mode);
    else if (mode === 'Vertical') place(x[Math.floor(x.length / 2)], mode);
    else setLine(null);
  }
  const full = useMemo(() => ({ x: edges(x), y: edges(y) }), [x, y]);
  const seen = view || full;
  const shape = `${x.length}/${y.length}/${x[0]}/${x.at(-1)}/${y[0]}/${y.at(-1)}`;
  useEffect(() => {
    setView(null);
    setCursor(null);
  }, [shape]);
  // The color range follows what is on screen; a log scale starts at the smallest positive value there.
  const bounds = useMemo(() => {
    const within = (v, [a, b]) => v >= Math.min(a, b) && v <= Math.max(a, b);
    const columns = x.map((v, i) => (within(v, seen.x) ? i : -1)).filter((i) => i >= 0);
    let low = Infinity, high = -Infinity;
    z.forEach((row, j) => within(y[j], seen.y) && columns.forEach((i) => {
      const v = row[i];
      if (v == null || !Number.isFinite(v) || (log && v <= 0)) return;
      low = Math.min(low, v);
      high = Math.max(high, v);
    }));
    return low <= high ? [low, high > low ? high : low + Math.max(1e-9, Math.abs(low) * 0.01)] : null;
  }, [x, y, z, log, seen.x[0], seen.x[1], seen.y[0], seen.y[1]]);
  const limits = locked && !(log && locked[0] <= 0) ? locked : bounds;
  const values = useMemo(() => colorValues(z, log, limits?.[0] ?? 1, null, true), [log, z, limits?.[0]]);
  const lineouts = useMemo(() => {
    if (!cursor) return null;
    const near = (list, v) => list.reduce((best, p, i) => (Math.abs(p - v) < Math.abs(list[best] - v) ? i : best), 0);
    const i = near(x, cursor[0]), j = near(y, cursor[1]);
    return { at: [x[i], y[j]], value: z[j][i], x, y, row: z[j], column: z.map((row) => row[i]) };
  }, [cursor, x, y, z]);
  const profileAction = source.profileAction || (source.version ? 'workflow-profile' : 'result-profile');
  const profile = useData(line ? profileAction : null, {
    ...source,
    line,
    width,
    tool,
    band,
  }, 0, 0, profileAction === 'published-profile' ? 110 : 0);
  function pointerDown(e) {
    if (tool === 'Inspect' || e.button !== 0 || e.shiftKey || e.ctrlKey || e.metaKey) return;
    const p = mapPointer(e);
    if (!p?.inside || e.target.closest('.modebar')) return;
    e.preventDefault();
    e.stopPropagation();
    e.currentTarget.setPointerCapture(e.pointerId);
    origin.current = p;
  }
  function pointerMove(e) {
    if (!origin.current) return;
    const p = mapPointer(e),
      a = origin.current;
    if (p) setDrag([a.x, a.y, p.x, p.y]);
  }
  function pointerUp(e) {
    const a = origin.current;
    if (!a) return;
    const p = mapPointer(e);
    origin.current = null;
    setDrag(null);
    if (!p) return;
    if (aligned && (horizontal ? a.y === p.y : a.x === p.x)) return place(horizontal ? p.y : p.x);
    if (a.x === p.x && a.y === p.y) return;
    setBand(aligned);
    setLine([a.x, a.y, p.x, p.y]);
  }
  const overlay = cursorOverlay(lineouts, seen, log);
  const shapes = [...(layout.shapes || [])];
  const active = drag || line;
  const bandBounds = profile.result?.bounds;
  if (active) {
    const [x0, y0, x1, y1] = active;
    const [lo, hi] = (!drag && bandBounds) || (horizontal ? [y0, y1] : [x0, x1]);
    shapes.push({
      type: aligned && lo !== hi ? 'rect' : 'line',
      ...(horizontal
        ? { xref: 'paper', x0: 0, x1: 1, y0: lo, y1: hi }
        : tool === 'Vertical'
          ? { yref: 'paper', y0: 0, y1: 1, x0: lo, x1: hi }
          : { x0, y0, x1, y1 }),
      fillcolor: 'rgba(255,85,56,.22)',
      line: { color: '#ff5538', width: 2 },
    });
  }
  const axis =
    tool === 'Horizontal' ? xlabel : tool === 'Vertical' ? ylabel : 'Distance (source bins)';
  return (
    <section className="processed-map" ref={viewer}>
      <div className="map-heading">
        <h3>{title}</h3>
        <button
          title="Toggle full screen"
          aria-label="Toggle full screen"
          onClick={() =>
            document.fullscreenElement
              ? document.exitFullscreen()
              : viewer.current.requestFullscreen()
          }
        >
          <Maximize size={16} />
        </button>
      </div>
      {frames && <FrameStrip {...frames} />}
      <div className="actions">
        <Select
          label="Color map"
          options={Object.keys(palettes)}
          value={palette}
          set={setPalette}
        />
        <label>
          <input type="checkbox" checked={log} onChange={(e) => setLog(e.target.checked)} /> Log
        </label>
        <Contrast bounds={bounds} window={limits} log={log} scale={palette} set={setLocked}
          auto={!locked} setAuto={(on) => setLocked(on ? null : limits)} />
        <button disabled={!cursor} onClick={() => setCursor(null)}>Clear cursor</button>
        <div role="group" aria-label="Line cuts" className="cut-tools">
          {tools.map(([name, Icon]) => (
            <button key={name} aria-pressed={tool === name} onClick={() => changeTool(name)}>
              <Icon size={15} />
              {name}
            </button>
          ))}
        </div>
      </div>
      <div className="actions cut-options">
        {tool === 'Inspect' && <small>{HINT}. Cut tools average a band.</small>}
        {tool === 'Inspect' && rangeTool && <small>Draw a rectangle for {rangeTool}.</small>}
        {tool !== 'Inspect' && (
          <>
            {aligned && (
              <label>
                Position{' '}
                <input
                  type="range"
                  aria-label="Cut position"
                  min={Math.min(cross[0], cross.at(-1))}
                  max={Math.max(cross[0], cross.at(-1))}
                  step="any"
                  value={position ?? cross[0]}
                  onChange={(e) => place(+e.target.value)}
                />
              </label>
            )}
            <label>
              Width (bins){' '}
              <input
                type="number"
                min="1"
                max="100"
                value={band && bandBounds ? profile.result.bins : width}
                onChange={(e) => {
                  if (e.target.value && e.target.validity.valid) {
                    if (aligned && line) place(position);
                    setWidth(+e.target.value);
                  }
                }}
              />
            </label>
            <button disabled={!line} onClick={() => changeTool('Inspect')}>
              Clear line
            </button>
            <small>
              {aligned
                ? 'Click to move or drag to average a band.'
                : 'Drag across the map to draw a line.'}
            </small>
            {aligned && onBand && rangeTool !== 'Peak range' && (
              <button
                disabled={!bandBounds}
                onClick={() =>
                  onBand(tool, { x0: bandBounds[0], x1: bandBounds[1], y0: bandBounds[0], y1: bandBounds[1] })
                }
              >
                Add to recipe
              </button>
            )}
          </>
        )}
      </div>
      <div className="map-panels" data-profile={!!line}>
        <div
          className={tool === 'Inspect' ? 'map-canvas' : 'map-canvas cutting'}
          onPointerDownCapture={pointerDown}
          onPointerMove={pointerMove}
          onPointerUp={pointerUp}
          onPointerCancel={() => {
            origin.current = null;
            setDrag(null);
          }}
        >
          <GestureCanvas view={seen} full={full} onNavigate={setView} onCursor={setCursor}
            tool={tool === 'Inspect' ? 'Inspect' : 'Cut'}
            onSelection={(mode, a, b, dragged) => {
              if (mode !== 'Line profile' || !dragged) return;
              setTool('Straight line');
              setBand(false);
              setLine([a.x, a.y, b.x, b.y]);
            }}>
          <Plot
            traces={[
              {
                type: 'heatmap',
                x,
                y,
                z: values,
                customdata: z,
                colorscale: palettes[palette],
                ...(limits ? { zmin: log ? Math.log10(limits[0]) : limits[0], zmax: log ? Math.log10(limits[1]) : limits[1] } : {}),
                hovertemplate: 'x: %{x}<br>y: %{y}<br>Value: %{customdata}<extra></extra>',
                colorbar: { title: { text: log ? 'log₁₀' : 'Linear' } },
              },
              ...overlay.traces,
            ]}
            layout={{
              ...layout,
              title: undefined,
              plot_bgcolor: MASKED,
              annotations: overlay.annotations,
              shapes: [...overlay.shapes, ...shapes],
              dragmode: tool === 'Inspect' ? 'zoom' : false,
              uirevision: `${xlabel}/${ylabel}`,
              xaxis: { range: seen.x, title: { text: xlabel }, showgrid: false, zeroline: false },
              yaxis: { range: seen.y, title: { text: ylabel }, showgrid: false, zeroline: false },
            }}
            onBox={tool === 'Inspect' && rangeTool ? (s) => onBand(rangeTool, s) : undefined}
            onView={(e) => {
              if (e['xaxis.autorange'] || e['yaxis.autorange']) return setView(null);
              const range = (axis) => e[`${axis}axis.range`] || (`${axis}axis.range[0]` in e ? [e[`${axis}axis.range[0]`], e[`${axis}axis.range[1]`]] : seen[axis]);
              setView({ x: range('x'), y: range('y') });
            }}
          /></GestureCanvas>
          {log && <small>Log₁₀ color. Grey: no data or negative. Cuts use original values.</small>}
        </div>
        <ErrorText value={profile.error} />
        {line && !profile.error && (
          <ProfilePlot
            key={tool}
            result={profile.result}
            axis={axis}
            label={valueLabel}
            description={`${frames ? (frames.displayed < 0 ? 'Merged · ' : `Frame ${frames.displayed} · `) : ''}${bandBounds ? `${horizontal ? ylabel : xlabel}: ${bandBounds.map(short).join(' – ')} · ${profile.result.bins} bins` : `${line.slice(0, 2).map(short).join(', ')} → ${line.slice(2).map(short).join(', ')} · ${width} bins`}`}
          />
        )}
      </div>
    </section>
  );
}
