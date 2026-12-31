import React, { useEffect, useRef, useState } from 'react';
import { Contrast, palettes } from './contrast';
import { colorValues, cursorOverlay, HINT, logFloor, MASKED, qAt } from './imageView';
import { download, ErrorText, Plot, request, Select, Table, Tree, useData } from './ui';
import PeakMaps from './peaks';
import CompareIQ from './comparison';
import { columnName, defaultAxes } from './columns';
import { images, perImage, seconds, words } from './estimate';
import { fieldName, known, scanLabel } from './scans';
import Visible from './Visible';
import RunNotes from './RunNotes';
import FrameIq from './FrameIq';
import GeometryOptions from './parameters';
import TechniqueProcess from './TechniqueProcess';
import Waterfall from './Waterfall';
import ProcessedMap, { FrameStrip, useFrameData } from './ProcessedMap';
import { GestureCanvas, LineMeasurements, PixelSummary, RoiMeasurements } from './ImageMeasurements';

export function Primary({ columns, frame, setFrame, compact = false, compare = [], stream, rev, startDoc }) {
  const keys = Object.keys(columns).filter((k) => !k.startsWith('ts_')),
    numeric = keys.filter((k) => columns[k].some((v) => typeof v === 'number'));
  const used = new Set(),
    words = Object.fromEntries(keys.map((k) => {
      const w = columnName(k);
      const label = used.has(w) ? `${w} (${k})` : w;
      used.add(w);
      return [k, label];
    })),
    named = (list) => list.map((k) => (k ? [k, words[k]] : ['', 'none']));
  const auto = defaultAxes(columns, startDoc);
  const [x, setX] = useState(''),
    [y, setY] = useState(''),
    [chosenZ, setZ] = useState(null);
  const [model, setModel] = useState('Gaussian'),
    [fit, setFit] = useState(null),
    [error, fail] = useState('');
  const [ys, setYs] = useState([]),
    [sort, setSort] = useState(''),
    [reverse, setReverse] = useState(false),
    [palette, setPalette] = useState('Viridis'),
    [logColor, setLogColor] = useState(false),
    [equal, setEqual] = useState(false);
  useEffect(() => {
    setFit(null);
    fail('');
  }, [columns, x, y, ys, chosenZ, model]);
  const z = chosenZ ?? (numeric.includes(auto.z) ? auto.z : '');
  const xKey = numeric.includes(x) ? x : numeric.includes(auto.x) ? auto.x : numeric[0],
    yKey = numeric.includes(y) ? y : numeric.includes(auto.y) && auto.y !== xKey ? auto.y : numeric.find((k) => k !== xKey) || xKey;
  const other = useData(
    compare.length && xKey && yKey && !z ? 'scalar-overlay' : null,
    { uids: compare, stream, x: xKey, y: yKey, extra: ys.filter((k) => k !== yKey) },
    rev,
  );
  if (!keys.length) return <p>No scalars in this stream.</p>;
  const order = columns[keys[0]].map((_, i) => i);
  if (sort && columns[sort])
    order.sort(
      (a, b) =>
        String(columns[sort][a] ?? '').localeCompare(String(columns[sort][b] ?? ''), undefined, {
          numeric: true,
        }) * (reverse ? -1 : 1),
    );
  const ordered = (k) => order.map((i) => columns[k]?.[i]);
  const trace = {
    x: ordered(xKey),
    y: ordered(yKey),
    customdata: order,
    name: words[yKey],
    type: 'scatter',
    mode: z ? 'markers' : 'lines+markers',
    marker: z
      ? {
          color: ordered(z).map((v) => (logColor ? (v > 0 ? Math.log10(v) : null) : v)),
          colorscale: palette,
          showscale: true,
        }
      : {},
  };
  let raster = null;
  if (z && xKey !== yKey) {
    const xs = [...new Set(trace.x.filter(Number.isFinite))].sort((a, b) => a - b),
      yv = [...new Set(trace.y.filter(Number.isFinite))].sort((a, b) => a - b);
    if (xs.length > 1 && yv.length > 1 && xs.length * yv.length === order.length) {
      const xi = new Map(xs.map((v, i) => [v, i])),
        yi = new Map(yv.map((v, i) => [v, i]));
      const ids = yv.map(() => Array(xs.length).fill(null));
      order.forEach((i) => {
        if (yi.has(columns[yKey][i]) && xi.has(columns[xKey][i]))
          ids[yi.get(columns[yKey][i])][xi.get(columns[xKey][i])] = i;
      });
      if (ids.every((r) => r.every((i) => i !== null)))
        raster = {
          type: 'heatmap',
          x: xs,
          y: yv,
          customdata: ids,
          z: ids.map((r) =>
            r.map((i) =>
              logColor ? (columns[z][i] > 0 ? Math.log10(columns[z][i]) : null) : columns[z][i],
            ),
          ),
          colorscale: palette,
        };
    }
  }
  return (
    <>
      <div className="actions">
        <Select label="X" value={xKey} set={setX} options={named(numeric)} />
        <Select label="Y" value={yKey} set={setY} options={named(numeric)} />
        <Select label="Color by" value={z} set={setZ} options={named(['', ...numeric])} />
        {z ? (
          <>
            <Select
              label="Map colors"
              value={palette}
              set={setPalette}
              options={['Viridis', 'Hot', 'Turbo']}
            />
            <label>
              <input
                type="checkbox"
                checked={logColor}
                onChange={(e) => setLogColor(e.target.checked)}
              />
              Log color
            </label>
            <label>
              <input type="checkbox" checked={equal} onChange={(e) => setEqual(e.target.checked)} />
              Equal aspect
            </label>
          </>
        ) : (
          <label>
            Additional signals
            <select
              multiple
              value={ys}
              onChange={(e) => setYs(Array.from(e.target.selectedOptions, (o) => o.value))}
            >
              {numeric
                .filter((k) => k !== yKey)
                .map((k) => (
                  <option key={k} value={k}>{words[k]}</option>
                ))}
            </select>
          </label>
        )}
        {!compact && (
          <>
            <Select
              label="Sort rows and traces by"
              value={sort}
              set={setSort}
              options={named(['', ...keys])}
            />
            <label>
              <input
                type="checkbox"
                checked={reverse}
                onChange={(e) => setReverse(e.target.checked)}
              />
              Descending
            </label>
          </>
        )}
      </div>
      {!compact && !z && (
        <>
          <Select
            label="Fit"
            options={['None', 'Gaussian', 'Knife edge']}
            value={model}
            set={setModel}
          />
          <button
            disabled={model === 'None'}
            onClick={async () => {
              try {
                const signals = Object.fromEntries(
                  [yKey, ...ys].filter((k) => columns[k]).map((k) => [k, columns[k]]),
                );
                setFit(await request('fit-series', { x: columns[xKey], signals, model }));
              } catch (e) {
                fail(e.message);
              }
            }}
          >
            Fit curve
          </button>
          {Object.entries(fit || {}).map(([name, f]) => (
            <p key={name}>
              {words[name] || name}:{' '}
              {f.error || `Center ${f.center?.toPrecision(5)} · FWHM ${f.fwhm?.toPrecision(5)}`}
            </p>
          ))}
          <ErrorText value={error} />
        </>
      )}
      <ErrorText value={other.error} />
      <Plot
        traces={[
          raster || trace,
          ...(!z
            ? ys
                .filter((k) => k !== yKey && columns[k])
                .map((k) => ({ ...trace, name: words[k], y: ordered(k) }))
            : []),
          ...Object.entries(other.result || {}).map(([key, curve]) => ({
            ...curve,
            name: `${scanLabel(key.split(' · ')[0])}${key.includes(' · ') ? ` · ${words[key.split(' · ')[1]] || key.split(' · ')[1]}` : ''}`,
            mode: 'lines+markers',
          })),
          ...Object.entries(fit || {})
            .filter(([, f]) => !f.error)
            .map(([name, f]) => ({ x: f.x, y: f.y, mode: 'lines', name: `Fit: ${words[name] || name}` })),
        ]}
        layout={{
          xaxis: { title: { text: words[xKey] } },
          yaxis: { title: { text: words[yKey] }, scaleanchor: z && equal ? 'x' : undefined },
          shapes: [
            {
              type: 'line',
              x0: columns[xKey]?.[frame],
              x1: columns[xKey]?.[frame],
              y0: 0,
              y1: 1,
              yref: 'paper',
            },
          ],
        }}
        onClick={(point) => {
          if (Number.isInteger(point.customdata)) setFrame(point.customdata);
        }}
      />
      {!compact && (
        <Table rows={order.map((i) => Object.fromEntries(keys.map((k) => [words[k], columns[k][i]])))} />
      )}
    </>
  );
}

export function Detector({
  uid,
  alone,
  stream,
  field,
  index,
  live,
  fallback,
  follow,
  rev,
  log,
  scale = 'Viridis',
  onMask,
  onFrame,
  reportRange,
  tool,
  onSelection,
  polygons = [],
  points = [],
  contrast = [],
  dynamic = false,
  rois = [],
  view = {},
  onView,
  onNavigate,
  cursor,
  onCursor,
  settle = 0,
  geometry,
}) {
  // Stepping fast asks for one image only when it stops, and for the next one in advance.
  const [asked, setAsked] = useState(index);
  useEffect(() => {
    const timer = setTimeout(() => setAsked(index), settle);
    return () => clearTimeout(timer);
  }, [index]);
  // Ask for the part on screen, once the view has settled, so that zooming in shows every pixel.
  const [region, setRegion] = useState(null);
  const area = view.x && view.y ? JSON.stringify([Math.floor(view.x[0]), Math.ceil(view.x[1]), Math.floor(view.y[0]), Math.ceil(view.y[1])]) : null;
  useEffect(() => {
    const timer = setTimeout(() => setRegion(area && JSON.parse(area)), 120);
    return () => clearTimeout(timer);
  }, [area]);
  const response = useData(
    field ? 'frame' : null,
    { uid, stream, field, index: settle ? asked : index, live, follow, statistics: true, ...(settle ? { ahead: true } : {}), ...(region ? { region } : {}), ...(cursor ? { cursor } : {}) },
    rev,
    fallback ? 5000 : 0,
  );
  const mask = useData(
    dynamic && field ? 'dynamic-mask' : null,
    { uid, stream, field, index: settle ? asked : index, ...(region ? { region } : {}) },
    rev,
  );
  useEffect(() => onMask?.(!mask.loading), [mask.loading]);
  // The last image stays until the next one is here; its own frame number is shown with it.
  const source = `${uid}/${stream}/${field}`, held = useRef({});
  if (response.result) held.current = { source, result: response.result };
  const result = response.result || (!response.error && held.current.source === source ? held.current.result : null), { error } = response;
  useEffect(() => {
    if (result) onFrame?.(result);
  }, [result]);
  useEffect(() => {
    if (result && !result.rgb) {
      const id = JSON.stringify([uid, stream, field, index]);
      reportRange(id, result);
      return () => reportRange(id, null);
    }
  }, [uid, stream, field, index, result]);
  if (!result) return <p>{/not found/i.test(error) ? `${scanLabel(uid)}: this scan has no ${fieldName(field)} images.` : error || (field ? 'Loading frame…' : 'No detector selected.')}</p>;
  if (result.rgb)
    return (
      <Plot
        fill
        traces={[
          {
            type: 'image',
            z: result.z,
            x0: result.x[0],
            y0: result.y[0],
            dx: result.x[1] - result.x[0],
            dy: result.y[1] - result.y[0],
          },
        ]}
        layout={{
          title: { text: `${scanLabel(uid)} · picture ${result.index + 1} of ${result.count}` },
          xaxis: { range: view.x, autorange: !view.x },
          yaxis: { range: view.y, autorange: view.y ? false : 'reversed' },
          uirevision: `${uid}/${field}`,
        }}
        onView={onView}
      />
    );
  const full = { x: [0, result.shape[1]], y: [0, result.shape[0]] };
  const seen = view.x && view.y ? view : full;
  // A mask for another part or frame does not fit this image
  const valid = mask.result?.x.length === result.x.length && mask.result.x[0] === result.x[0] && mask.result.y[0] === result.y[0]
    && mask.result.y.length === result.y.length ? mask.result.z : null;
  const z = colorValues(result.z, log, contrast[0] ?? 1, valid);
  const saxs = field?.startsWith('pil2M') ? geometry?.saxs : null, [rows] = result.shape;
  const q = cursor && result.cross && saxs ? qAt(saxs, geometry.pixel_mm, rows, result.cross.label[0], result.cross.label[1]) : null;
  const cross = cursorOverlay(cursor && result.cross, seen, log, ['x', 'y'], q == null ? '' : `  q ${q.toPrecision(3)} nm⁻¹`);
  return (
    <>
      <p>
        {alone ? null : <><span title={uid}>{scanLabel(uid)}</span> · </>}{fieldName(field)} · image {result.index + 1} of {result.count} · {result.shape.join(' × ')} pixels
      </p>
      <GestureCanvas tool={tool} onSelection={onSelection} view={seen} full={full} onNavigate={onNavigate} onCursor={onCursor}><Plot
        fill
        traces={[
          {
            type: 'heatmap',
            x: result.x,
            y: result.y,
            z,
            customdata: result.z,
            hovertemplate: 'Column %{x}, row %{y}: %{customdata} counts<extra></extra>',
            zmin:
              contrast[0] !== '' && contrast[0] != null
                ? log
                  ? Math.log10(contrast[0])
                  : +contrast[0]
                : undefined,
            zmax:
              contrast[1] !== '' && contrast[1] != null
                ? log
                  ? Math.log10(contrast[1])
                  : +contrast[1]
                : undefined,
            colorscale: palettes[scale],
            showscale: false,
          },
          ...cross.traces,
          ...(saxs ? [{ type: 'scatter', mode: 'markers', x: [saxs.col + 0.5], y: [rows - saxs.row], name: 'Beam centre', hovertemplate: 'Beam centre, from the calculation<extra></extra>',
            marker: { symbol: 'cross-thin-open', size: 16, line: { color: '#ff4fd8', width: 1.5 } }, showlegend: false }] : []),
          ...polygons
            .filter((p) => p.x.length)
            .map((p) => ({
              type: 'scatter',
              mode: 'lines',
              x: [...p.x, p.x[0]],
              y: [...p.y, p.y[0]],
              name: p.name,
            })),
          ...(points.length
            ? [
                {
                  type: 'scatter',
                  mode: 'lines+markers',
                  name: 'Draft points',
                  x: points.map((p) => p[0]),
                  y: points.map((p) => p[1]),
                },
              ]
            : []),
        ]}
        layout={{
          uirevision: `${uid}/${stream}/${field}`,
          dragmode: onSelection && tool !== 'Inspect' ? false : 'zoom',
          plot_bgcolor: MASKED,
          annotations: cross.annotations,
          shapes: [...cross.shapes, ...rois.map((r) => ({
            type: 'rect',
            x0: r.x - r.width / 2,
            x1: r.x + r.width / 2,
            y0: r.y - r.height / 2,
            y1: r.y + r.height / 2,
            line: { color: '#B2D33B' },
          }))],
          xaxis: {
            range: seen.x,
            showgrid: false, zeroline: false,
            title: { text: 'Display column (px)' },
          },
          yaxis: {
            range: seen.y,
            showgrid: false, zeroline: false,
            title: { text: 'Display row (px)' },
          },
        }}
        onView={onView}
      /></GestureCanvas>
      <ErrorText value={mask.error} />
    </>
  );
}

let lastField = ''; // the detector chosen last, also after another page or scan
// How pictures are shown stays the same for the next scan and the next visit.
function useLook(name, first) {
  const key = `smi.image.${name}`;
  const [value, set] = useState(() => { try { return JSON.parse(localStorage.getItem(key)) ?? first; } catch { return first; } });
  return [value, (next) => { localStorage.setItem(key, JSON.stringify(next)); set(next); }];
}

export function Explore({
  uids,
  stream,
  columns,
  images,
  savedRois,
  job,
  frame,
  setFrame,
  grid,
  live,
  fallback,
  setLive,
  rev,
  start,
  masks,
  setMasks,
  notify,
  updated,
  startDoc,
}) {
  const [more, setMore] = useLook('more', false);
  const fields = Object.keys(images),
    [choice, choose] = useState(lastField),
    [log, setLog] = useLook('log', true),
    [scale, setScale] = useLook('scale', 'Viridis');
  const [follow, setFollow] = useState(true),
    [reported, setReported] = useState({}),
    [rois, setRois] = useState([]);
  const field = fields.includes(choice) ? choice : fields[0],
    n = (live ? reported.count : 0) || images[field]?.[0] || 1;
  const [gridPage, setGridPage] = useState(0),
    [picked, setLabel] = useState(null);
  const scanValues = useData(grid ? 'scan-axes' : null, { uid: uids[0] }, rev).result?.labels;
  const label = picked ?? (scanValues?.some(Boolean) ? 'Scan values' : 'frame');
  const [tileCount, setTileCount] = useState(8),
    [overlay, setOverlay] = useState(''),
    [expanded, expand] = useState(false);
  const stage = useRef(null), [loaded, setLoaded] = useState({}), [geometry, setGeometry] = useState(null);
  const alone = !grid && !live && uids.length === 1 && !reported.rgb && stream === 'primary';
  useEffect(() => {
    const update = () => expand(document.fullscreenElement === stage.current);
    document.addEventListener('fullscreenchange', update);
    return () => document.removeEventListener('fullscreenchange', update);
  }, []);
  useEffect(() => {
    if (!overlay) return;
    const close = (e) => {
      if (e.key === 'Escape') setOverlay('');
    };
    window.addEventListener('keydown', close);
    return () => window.removeEventListener('keydown', close);
  }, [overlay]);
  const others = useData(
    grid && field && uids.length > 1 ? 'grid-context' : null,
    { uids: uids.slice(1), field, stream, label },
    rev,
  );
  const countFor = (uid) => (uid === uids[0] ? n : others.result?.[uid]?.count || 0);
  const maxFrames = Math.max(n, ...Object.values(others.result || {}).map((v) => v.count));
  const totalImages = uids.reduce((sum, id) => sum + countFor(id), 0),
    pageCount = Math.max(1, Math.ceil(totalImages / tileCount));
  const currentPage = Math.min(gridPage, pageCount - 1);
  const cells = grid
    ? gridCells(uids, countFor, currentPage * tileCount, tileCount, maxFrames)
    : uids.map((uid) => [uid, frame]);
  const [contrast, setContrast] = useState(['', '']),
    [dynamic, setDynamic] = useLook('mask', false),
    [locked, setLocked] = useState(false);
  const [view, setView] = useState({}), [cursor, setCursor] = useState(null);
  const [roiIndex, setRoiIndex] = useState(0), [maskReady, setMaskReady] = useState(true);
  const [stack, setStack] = useState(null);
  const [ranges, setRanges] = useState({});
  function reportRange(id, result) {
    setRanges((prev) => {
      const next = { ...prev };
      if (result?.visible) next[id] = result.visible;
      else delete next[id];
      return next;
    });
  }
  const values = Object.values(ranges);
  // The color range follows what is on screen. 0 is part of it on a linear scale.
  const top = Math.max(0, ...values.map((r) => r[1]));
  const bounds = !values.length ? null : log ? [logFloor(top || 10), top > logFloor(top || 10) ? top : 10] : [0, top || 1];
  const windowCounts = contrast.every(Number.isFinite) && bounds
    ? [log && contrast[0] <= 0 ? Math.min(bounds[0], contrast[1] / 10) : contrast[0], contrast[1]]
    : bounds;
  function syncView(e) {
    setView((prev) => {
      const next = { ...prev };
      for (const axis of ['x', 'y']) {
        const k = axis + 'axis';
        if (e[k + '.autorange']) delete next[axis];
        else if (Array.isArray(e[k + '.range'])) next[axis] = e[k + '.range'];
        else if (k + '.range[0]' in e) next[axis] = [e[k + '.range[0]'], e[k + '.range[1]']];
      }
      return JSON.stringify(prev) === JSON.stringify(next) ? prev : next;
    });
  }
  useEffect(() => {
    if (!locked) setContrast(['', '']);
  }, [frame, field, currentPage, log, locked]);
  const [tool, setTool] = useState('Inspect'),
    [points, setPoints] = useState([]),
    [polygonPoints, setPolygonPoints] = useState([]),
    [width, setWidth] = useState(1),
    [mask, setMask] = useState(null);
  useEffect(() => {
    if (tool !== 'Mask polygon' || !polygonPoints.length) return;
    const cancel = (e) => {
      if (e.key === 'Escape') setPolygonPoints([]);
    };
    window.addEventListener('keydown', cancel);
    return () => window.removeEventListener('keydown', cancel);
  }, [tool, polygonPoints.length]);
  const context = { uid: uids[0], stream, field };
  useEffect(() => {
    if (job?.label === 'Stack line profile' && job.state === 'complete') setStack(job.result);
  }, [job]);
  const currentStack = stack?.uid === uids[0] && stack?.stream === stream && stack?.field === field ? stack : null;
  const [roiEdited, setRoiEdited] = useState(false);
  useEffect(() => {
    if (!roiEdited && field && savedRois) setRois(savedRois[field] || []);
  }, [savedRois, roiEdited, field]);
  useEffect(() => {
    setRois(savedRois?.[field] || []);
    setRoiEdited(false);
    setGridPage(0);
    setReported({});
    setPoints([]);
    setPolygonPoints([]);
    setMask(null);
    setView({});
    setCursor(null);
    setRoiIndex(0);
    setOverlay('');
  }, [uids[0], stream, field]);
  async function maskAction(action, args) {
    try {
      setMask(await request(action, { ...context, ...args }));
    } catch (e) {
      notify(e.message);
    }
  }
  function selectTool(v) {
    setTool(v);
    setOverlay(v === 'Intensity histogram' ? v : '');
  }
  function selection(mode, a, b, dragged) {
    if (mode === 'Rectangle ROI') {
      if (dragged) box({x0:a.x,y0:a.y,x1:b.x,y1:b.y});
    } else if (mode === 'Mask polygon') setPolygonPoints(prev => [...prev,[b.x,b.y]]);
    else {
      const next = dragged ? [[a.x,a.y],[b.x,b.y]] :
        points.length === 1 ? [points[0],[b.x,b.y]] : [[b.x,b.y]];
      setPoints(next);
      if (next.length === 2) setOverlay('Line profiles');
    }
  }
  function box(s) {
    setRoiEdited(true);
    const width = Math.abs(s.x1 - s.x0),
      height = Math.abs(s.y1 - s.y0);
    if (width && height) {
      let number = rois.length + 1;
      while (rois.some(r => r.name === `ROI ${number}`)) number++;
      setRoiIndex(rois.length);
      setOverlay('ROIs');
      setRois([...rois, { name: `ROI ${number}`, x: (s.x0 + s.x1) / 2, y: (s.y0 + s.y1) / 2, width, height }]);
    }
  }
  return (
    <section className="image-workbench" ref={stage}>
      {!grid && uids.length === 1 && <RunNotes uid={uids[0]} startDoc={startDoc} rev={live ? rev : 0} />}
      <div className="actions image-toolbar">
        <label>Detector <select aria-label="Detector" value={field || ''} onChange={(e) => {
          choose(e.target.value);
          lastField = e.target.value;
          setFrame(0);
        }}>{fields.map((f) => <option key={f} value={f}>{fieldName(f)}</option>)}</select></label>
        <label>
          <input type="checkbox" checked={log} onChange={(e) => setLog(e.target.checked)} />
          Log
        </label>
        {!grid && !live && stream === 'primary' && (
          <label>
            <input
              type="checkbox"
              checked={dynamic}
              onChange={(e) => setDynamic(e.target.checked)}
            />
            Grey out mask{dynamic && !maskReady && <small className="working"> reading…</small>}
          </label>
        )}
      {!grid && (
        <label>
          Frame{' '}
          <input
            type="range"
            min="0"
            max={n - 1}
            value={live && follow ? (reported.index ?? 0) : frame}
            onChange={(e) => {
              setFollow(false);
              setFrame(+e.target.value);
            }}
          />
        </label>
      )}
      {!grid && (
        <label>
          Image number{' '}
          <input
            type="number"
            min="1"
            max={n}
            value={frame + 1}
            onChange={(e) => {
              setFollow(false);
              setFrame(Math.max(0, Math.min(n - 1, e.target.value - 1)));
            }}
          />
        </label>
      )}
      {!grid && Number.isFinite(columns?.energy_energy?.[frame]) && (
        <b title="Photon energy of this image">{columns.energy_energy[frame].toFixed(1)} eV</b>
      )}
        {live && (
          <label>
            <input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} />
            Follow latest frame
          </label>
        )}
      </div>
      <details className="more-tools" open={more} onToggle={(e) => setMore(e.currentTarget.open)}>
        <summary>Colours, range and tools</summary>
        <div className="actions image-toolbar">
        <Contrast
          bounds={bounds}
          window={windowCounts}
          log={log}
          scale={scale}
          set={(limits) => {
            setContrast(limits);
            setLocked(true);
          }}
          auto={!locked}
          setAuto={(on) => {
            setContrast(on || !windowCounts ? ['', ''] : windowCounts);
            setLocked(!on);
          }}
        />
        <Select
          label="Scale"
          options={['Viridis', 'Gray', 'Hot', 'Turbo']}
          value={scale}
          set={setScale}
        />
        {!grid &&
          (reported.rgb ? ['Linked scalars'] : live ? ['Linked scalars', 'Intensity histogram'] : ['Linked scalars', 'ROIs', 'Line profiles', 'Intensity histogram']).map((k) => (
            <button
              key={k}
              aria-expanded={overlay === k}
              onClick={() => setOverlay(overlay === k ? '' : k)}
            >
              {k}
            </button>
          ))}
        {!grid && (
          <label>
            <input type="checkbox" checked={live} onChange={(e) => setLive(e.target.checked)} />
            Live refresh
          </label>
        )}
        <button
          onClick={() => {
            const operation = expanded
              ? document.exitFullscreen()
              : stage.current.requestFullscreen();
            operation.catch((e) => notify(e.message));
          }}
        >
          {expanded ? 'Exit full screen' : 'Full screen'}
        </button>
        </div>
      </details>
      {!grid && !live && !reported.rgb && (
        <div className="actions">
          <Select
            label="Image tool"
            value={tool}
            set={selectTool}
            options={['Inspect', 'Line profile', 'Rectangle ROI', 'Intensity histogram', 'Mask polygon']}
          />
          <button disabled={!cursor} onClick={() => setCursor(null)}>Clear cursor</button>
          {['Inspect','Intensity histogram'].includes(tool) && <small>{HINT}</small>}
          {tool === 'Rectangle ROI' && <small>Drag a rectangle to measure its pixels.</small>}
          {tool === 'Line profile' && (
            <>
              <span>Drag a line or click two endpoints. Choose Inspect to zoom.</span>
              <label>
                Width (px)
                <input
                  type="number"
                  min="1"
                  max="100"
                  value={width}
                  onChange={(e) => { if (e.target.value && e.target.validity.valid) setWidth(+e.target.value); }}
                />
              </label>
              <button disabled={points.length < 2} onClick={() => setOverlay('Line profiles')}>
                Show profile
              </button>
              <button
                onClick={() => {
                  setPoints([]);
                }}
              >
                Clear line
              </button>
              {points.length === 2 && (
                <small>
                  Length{' '}
                  {Math.hypot(points[1][0] - points[0][0], points[1][1] - points[0][1]).toFixed(2)}{' '}
                  px · angle{' '}
                  {(
                    (Math.atan2(points[1][1] - points[0][1], points[1][0] - points[0][0]) * 180) /
                    Math.PI
                  ).toFixed(2)}
                  °
                </small>
              )}
            </>
          )}
          {tool === 'Mask polygon' && (
            <>
              <small>Click the corners, then Add polygon. Escape starts the corners again.</small>
              <button onClick={() => maskAction('mask', {})}>Load default mask</button>
              <label>
                Import normalized mask JSON{' '}
                <input
                  type="file"
                  accept=".json"
                  onChange={async (e) => {
                    try {
                      const file = e.target.files[0];
                      if (file) await maskAction('mask', { mask: JSON.parse(await file.text()) });
                    } catch (err) {
                      notify(err.message);
                    }
                  }}
                />
              </label>
              {mask && (
                <>
                  <button
                    disabled={polygonPoints.length < 3}
                    onClick={() => {
                      maskAction('mask-edit', {
                        polygons: [
                          ...mask.polygons,
                          {
                            name: `region-${Date.now()}`,
                            kind: 'static',
                            x: polygonPoints.map((p) => p[0]),
                            y: polygonPoints.map((p) => p[1]),
                          },
                        ],
                      });
                      setPolygonPoints([]);
                    }}
                  >
                    Add polygon from clicks
                  </button>
                  <select
                    aria-label="Remove polygon"
                    value=""
                    onChange={(e) => {
                      const i = Number(e.target.value);
                      if (window.confirm(`Remove ${mask.polygons[i].name} from the mask?`))
                        maskAction('mask-edit', { polygons: mask.polygons.filter((_, j) => j !== i) });
                    }}
                  >
                    <option value="">Remove polygon…</option>
                    {mask.polygons.map((p, i) => (
                      <option key={i} value={i}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                  <details>
                    <summary>Edit polygon vertices</summary>
                    {mask.polygons.map((poly, i) => (
                      <form
                        key={JSON.stringify(poly)}
                        onSubmit={(e) => {
                          e.preventDefault();
                          try {
                            const vertices = JSON.parse(new FormData(e.target).get('vertices'));
                            if (
                              !Array.isArray(vertices) ||
                              vertices.length < 3 ||
                              !vertices.every(
                                (p) =>
                                  Array.isArray(p) && p.length === 2 && p.every(Number.isFinite),
                              )
                            )
                              throw Error('Enter at least three [x,y] pairs');
                            maskAction('mask-edit', {
                              polygons: mask.polygons.map((p, j) =>
                                j === i
                                  ? {
                                      ...p,
                                      x: vertices.map((v) => v[0]),
                                      y: vertices.map((v) => v[1]),
                                    }
                                  : p,
                              ),
                            });
                          } catch (err) {
                            notify(err.message);
                          }
                        }}
                      >
                        <label>
                          {poly.name}
                          <textarea
                            name="vertices"
                            defaultValue={JSON.stringify(poly.x.map((x, j) => [x, poly.y[j]]))}
                          />
                        </label>
                        <button>Apply vertices</button>
                      </form>
                    ))}
                  </details>
                  <button
                    onClick={() => {
                      setMasks({ ...masks, [mask.detector + '_mask']: mask.mask });
                      notify('Mask selected for the next reduction.');
                    }}
                  >
                    Use in Process
                  </button>
                  <button
                    onClick={() =>
                      download(
                        new Blob([JSON.stringify(mask.mask)], { type: 'application/json' }),
                        'mask.json',
                      )
                    }
                  >
                    Download mask
                  </button>
                </>
              )}
            </>
          )}
        </div>
      )}
      {grid && (
        <div className="actions">
          <Select
            label="Images per page"
            value={tileCount}
            options={[1, 2, 4, 8, 12, 16]}
            set={(v) => {
              setTileCount(+v);
              setGridPage(0);
            }}
          />
          <button disabled={!currentPage} onClick={() => setGridPage(currentPage - 1)}>
            Previous frames
          </button>
          <button
            disabled={currentPage + 1 >= pageCount}
            onClick={() => setGridPage(currentPage + 1)}
          >
            Next frames
          </button>
          <Select label="Frame label" options={[...(scanValues?.some(Boolean) ? ['Scan values'] : []), ...Object.keys(columns)]} value={label} set={setLabel} />
          <label>
            Grid page{' '}
            <input
              type="number"
              min="1"
              max={pageCount}
              value={currentPage + 1}
              onChange={(e) =>
                setGridPage(Math.max(0, Math.min(pageCount - 1, Math.floor(+e.target.value) - 1)))
              }
            />
          </label>
          <ErrorText value={others.error} />
        </div>
      )}
      {cells.length > 4 && <p role="status">
        {cells.length} pictures are chosen and {cells.filter(([uid, i]) => loaded[`${uid}/${i}`]).length} are loaded so far: each one is read when you scroll to it. Choose fewer scans to see them side by side.
      </p>}
      <div className={alone ? 'with-iq' : undefined}>
      <div className={'detector-stage ' + (grid || uids.length > 1 ? 'image-grid' : '')}>
        {cells.map(([uid, i]) => (
          <div key={grid ? `${uid}/${i}` : uid}>
            {grid && (
              <b>
                {label}:{' '}
                {(uid === uids[0] ? (label === 'Scan values' ? scanValues?.[i] : columns[label]?.[i]) : others.result?.[uid]?.labels[i]) ?? '—'}
              </b>
            )}
            <Visible first={uid === cells[0][0] && i === cells[0][1]} onSeen={() => setLoaded((prev) => (prev[`${uid}/${i}`] ? prev : { ...prev, [`${uid}/${i}`]: 1 }))}>
            <Detector
              settle={grid ? 0 : 150}
              geometry={alone && uid === uids[0] ? geometry : null}
              alone={alone}
              uid={uid}
              stream={stream}
              field={field}
              index={i}
              view={view}
              onView={syncView}
              reportRange={reportRange}
              contrast={windowCounts || []}
              dynamic={dynamic && !grid && !live && stream === 'primary'}
              rois={!grid && uid === uids[0] ? rois : []}
              polygons={tool === 'Mask polygon' ? mask?.polygons : undefined}
              points={!grid && uid === uids[0] ? (tool === 'Mask polygon' ? polygonPoints : points) : []}
              tool={tool === 'Intensity histogram' ? 'Inspect' : tool}
              onSelection={uid === uids[0] && !grid && !live ? selection : undefined}
              rev={rev}
              log={log}
              scale={scale}
              live={live}
              fallback={fallback}
              follow={live && follow}
              onNavigate={(next) => setView(next || {})}
              cursor={cursor}
              onCursor={setCursor}
              onMask={uid === uids[0] ? setMaskReady : undefined}
              onFrame={
                uid === uids[0] && !grid
                  ? ({ index, count, rgb, stats, histogram }) => setReported({ index, count, rgb, stats, histogram })
                  : undefined
              }
            />
            </Visible>
          </div>
        ))}
      </div>
      {alone && <FrameIq uid={uids[0]} index={frame} energy={+columns?.energy_energy?.[frame]} rev={rev} onGeometry={setGeometry} />}
      </div>
      {!grid && (
        <div className="image-overlay" hidden={!overlay}>
          <div className="overlay-heading">
            <b>{overlay}</b>
            <button aria-label="Close image tool" onClick={() => setOverlay('')}>
              Close
            </button>
          </div>
          {overlay === 'Intensity histogram' && <PixelSummary data={reported} label={`${field} · frame ${reported.index ?? frame}`} />}
          {!live && !reported.rgb && <div hidden={overlay !== 'Line profiles'}><LineMeasurements key={field} context={context} points={points} width={width}
            index={frame} visible={overlay === 'Line profiles'} stack={currentStack} start={start} busy={job?.state === 'running'} /></div>}
          <div hidden={overlay !== 'Linked scalars'}>
            <Primary
              compact
              startDoc={startDoc}
              columns={columns}
              frame={live && follow ? reported.index : frame}
              setFrame={(i) => {
                setFrame(i);
                setFollow(false);
              }}
            />
          </div>
          <div hidden={overlay !== 'ROIs'}>
            <p>Draw a rectangle to measure original pixel values. Saved stack statistics also appear in Primary.</p>
            <button disabled={live || !field || reported.rgb} onClick={() => selectTool('Rectangle ROI')}>Draw rectangle</button>
            {overlay === 'ROIs' && rois.length > 0 && !live && <>
              <label>Measure region <select value={Math.min(roiIndex,rois.length-1)} onChange={e => setRoiIndex(+e.target.value)}>
                {rois.map((r,i) => <option key={i} value={i}>{r.name}</option>)}
              </select></label>
              <RoiMeasurements context={context} roi={rois[Math.min(roiIndex,rois.length-1)]} index={frame} columns={columns} saved={savedRois?.[field]} rev={rev} job={job} start={start} />
            </>}
            {rois.map((r, i) => (
              <fieldset key={i} onChange={() => setRoiEdited(true)}>
                <label>
                  Name{' '}
                  <input
                    value={r.name}
                    onChange={(e) =>
                      setRois(rois.map((v, j) => (i === j ? { ...v, name: e.target.value } : v)))
                    }
                  />
                </label>
                {['x', 'y', 'width', 'height'].map((k) => (
                  <label key={k}>
                    {k}{' '}
                    <input
                      type="number"
                      step="any"
                      value={r[k]}
                      onChange={(e) =>
                        setRois(rois.map((v, j) => (i === j ? { ...v, [k]: +e.target.value } : v)))
                      }
                    />
                  </label>
                ))}
                <button
                  onClick={() => {
                    setRoiEdited(true);
                    setRois(rois.filter((_, j) => j !== i));
                  }}
                >
                  Delete region
                </button>
              </fieldset>
            ))}
            <button
              disabled={live || uids.length !== 1 || !rois.length}
              onClick={() => start('roi', { uid: uids[0], stream, field, rois })}
            >
              Compute ROI scalars
            </button>
            <button
              disabled={live || uids.length !== 1 || !field}
              onClick={async () => {
                try {
                  await request('save-rois', { ...context, rois });
                  updated();
                } catch (e) {
                  notify(e.message);
                }
              }}
            >
              Save definitions and clear old statistics
            </button>
            <button
              onClick={() => {
                setRoiEdited(true);
                setRois([]);
              }}
            >
              Clear draft rectangles
            </button>
          </div>
        </div>
      )}
    </section>
  );
}

// Frame-major paging keeps the same frame from different runs adjacent. Locate
// the first visible frame without materializing a list of the entire acquisition.
function gridCells(uids, countFor, offset, limit, maxFrames) {
  const preceding = (f) => uids.reduce((sum, uid) => sum + Math.min(f, countFor(uid)), 0);
  let lo = 0,
    hi = maxFrames;
  while (lo < hi) {
    const mid = Math.ceil((lo + hi) / 2);
    if (preceding(mid) <= offset) lo = mid;
    else hi = mid - 1;
  }
  let skip = offset - preceding(lo);
  const cells = [];
  for (let f = lo; f < maxFrames && cells.length < limit; f++)
    for (const uid of uids) {
      if (f >= countFor(uid)) continue;
      if (skip) {
        skip--;
        continue;
      }
      cells.push([uid, f]);
      if (cells.length === limit) break;
    }
  return cells;
}

export function Baselines({ uids, rev }) {
  const [filter, setFilter] = useState(''),
    [diff, setDiff] = useState(false);
  const data = useData('baselines', { uids }, rev);
  const merged = new Map();
  for (const [uid, rows] of Object.entries(data.result || {}))
    for (const r of rows) {
      const id = JSON.stringify([r.source, r.field]),
        item = merged.get(id) || { source: r.source, field: r.field };
      item[uid + ' before'] = r.before;
      item[uid + ' after'] = r.after;
      merged.set(id, item);
    }
  const rows = [...merged.values()].filter(
    (r) =>
      r.field.toLowerCase().includes(filter.toLowerCase()) &&
      (!diff ||
        new Set(uids.map((k) => JSON.stringify([r[k + ' before'], r[k + ' after']]))).size > 1),
  );
  return (
    <>
      <label>
        Field contains <input value={filter} onChange={(e) => setFilter(e.target.value)} />
      </label>
      <label>
        <input type="checkbox" checked={diff} onChange={(e) => setDiff(e.target.checked)} />
        Differing only
      </label>
      <ErrorText value={data.error} />
      <Table
        rows={rows.map((r) =>
          Object.fromEntries(
            ['source', 'field', ...uids.flatMap((u) => [u + ' before', u + ' after'])].map((k) => [
              k,
              r[k],
            ]),
          ),
        )}
      />
    </>
  );
}

export function Process(props) {
  const { recipe, setRecipe } = props;
  const technique = recipe.technique || 'Transmission';
  return (
    <>
      <Select
        label="Technique"
        value={technique}
        options={[
          'Transmission',
          'Grazing incidence',
          'GIWAXS',
          'GISAXS',
          'XRR',
          'NEXAFS',
          'CD-SAXS',
          'Transmission · sectors & series',
        ]}
        set={(value) =>
          setRecipe((prev) => ({
            ...prev,
            technique: value,
            geometry: value === 'Grazing incidence' ? 'grazing' : 'transmission',
          }))
        }
      />
      {['Transmission', 'Grazing incidence'].includes(technique) ? (
        <StandardProcess key={technique} {...props} />
      ) : (
        <TechniqueProcess
          {...props}
          key={technique}
          technique={technique.split(' ')[0].toLowerCase().replace('-', '')}
        />
      )}
    </>
  );
}

// Said before the calculation starts, since a large scan takes minutes.
function ProcessTime({ uids }) {
  const rows = uids.map((u) => known.get(u)), first = rows.slice(0, 1), all = seconds(rows);
  return <p role="status">
    Expected time: about {words(seconds(first))} for the first scan ({images(first)} images){uids.length > 1 && `, about ${words(all)} for all ${uids.length} (${images(rows)} images)`}.
    {all > 120 && ' This takes a while: you can cancel it, which takes a few seconds.'}
    {' '}{perImage() === 0.36 ? 'Estimated from earlier scans.' : 'Estimated from the last calculation on this computer.'}
  </p>;
}

function StandardProcess({
  uids,
  rev,
  start,
  standards,
  add,
  notify,
  masks,
  setMasks,
  stream,
  defaults,
  recipe,
  setRecipe,
  collectionUids,
}) {
  const uid = uids[0];
  const geometry = recipe.geometry,
    json = recipe[geometry];
  const setJson = (text) => setRecipe((prev) => ({ ...prev, [geometry]: text }));
  const [frame, setFrame] = useState('');
  const [picks, setPicks] = useState({}), [raw, setRaw] = useState(false);
  useEffect(() => setPicks({}), [uid]);
  const scanAxes = useData('scan-axes', { uid }, rev).result;
  const data = useFrameData(
    'products',
    { uid, ...(raw ? { raw: true } : {}) },
    { frame: frame === '' ? null : Number(frame) },
    rev,
  );
  const [standard, setStandard] = useState(''),
    [detector, setDetector] = useState('saxs'),
    [fit, setFit] = useState(null);
  const chosen = standards[standard] ? standard : Object.keys(standards)[0];
  const [windowQ, setWindowQ] = useState(null);
  useEffect(() => {
    setWindowQ(null);
  }, [chosen, detector, uid]);
  useEffect(() => setFit(null), [uid, rev, detector, chosen, json]);
  const [peaks, showPeaks] = useState(false);
  const [compare, setCompare] = useState(false);
  const [skip, setSkip] = useState(false);
  const [cache, setCache] = useState(null);
  const [skipCollected, setSkipCollected] = useState(false),
    [stage, setStage] = useState(true);
  const batchOptions = {
    skip_processed: skip,
    exclude: skipCollected ? collectionUids : [],
    stage,
  };
  const [tile, setTile] = useState(false);
  const gallery = useData(tile && uids.length > 1 ? 'map-comparison' : null, { uids }, rev);
  async function cacheAction(scope) {
    if (
      scope &&
      !window.confirm(
        `Clear ${scope} cache? ${scope === 'disk' ? 'Cached frames, ROI results and reductions will be lost.' : ''}`,
      )
    )
      return;
    try {
      setCache(
        await request(scope ? 'clear-cache' : 'cache-info', scope ? { scope, confirm: true } : {}),
      );
      if (scope === 'disk') notify('Disk cache cleared. Refresh data to reload.');
    } catch (e) {
      notify(e.message);
    }
  }
  let settings;
  try {
    settings = JSON.parse(json);
  } catch {
    settings = null;
  }
  function setOption(k, v) {
    if (settings) setJson(JSON.stringify({ ...settings, [k]: v }, null, 2));
  }
  function applyFit() {
    const k = detector + '_beam_delta_px',
      base = settings[k] || defaults[k];
    const updated = { ...settings, [k]: [base[0] + fit.drow_px, base[1] + fit.dcol_px] };
    if (detector === 'saxs' && fit.ddist_mm != null)
      updated.saxs_distance_delta_mm =
        (settings.saxs_distance_delta_mm ?? defaults.saxs_distance_delta_mm) + fit.ddist_mm;
    setJson(JSON.stringify(updated, null, 2));
    setFit(null);
  }
  function process(all) {
    try {
      const selectedMasks = { ...masks };
      if (geometry === 'grazing') delete selectedMasks.saxs_mask;
      start('reduce', {
        uids: all ? uids : [uid],
        geometry,
        ...(all ? batchOptions : {}),
        settings: { ...selectedMasks, ...JSON.parse(json), ...(Object.keys(picks).length ? { select: picks } : {}) },
      });
    } catch (e) {
      notify(e.message);
    }
  }
  async function calibrate(e) {
    e.preventDefault();
    setFit(null);
    const form = new FormData(e.target),
      settings = { detector, standard: chosen };
    if (windowQ) settings.q_window = windowQ;
    for (const k of [
      'order',
      'wavelength',
      'distance',
      'pixel',
      'half_width',
      'chi_min',
      'chi_max',
      'snr_threshold',
      'bg_order',
    ])
      settings[k] = Number(form.get(k));
    if (form.get('orders')?.trim())
      settings.orders = form
        .get('orders')
        .split(',')
        .map((s) => Number(s.trim()));
    try {
      setFit(await request('calibrate', { uid, settings }));
    } catch (e) {
      notify(e.message);
    }
  }
  return (
    <>
      <div className="actions">
        {(geometry === 'transmission'
          ? [
              ['n_q', 3000],
              ['n_chi', 360],
            ]
          : [
              ['n_qxy', 500],
              ['n_qz', 500],
            ]
        ).map(([k, fallback]) => (
          <label key={k}>
            {k}{' '}
            <input
              type="number"
              min="2"
              max="8192"
              value={settings?.[k] ?? fallback}
              onChange={(e) => setOption(k, +e.target.value)}
            />
          </label>
        ))}
      </div>
      <details>
        <summary>Reduction parameters, masks, cuts and peaks</summary>
        {settings && (
          <>
            <p>Blank values use backend defaults.</p>
            {geometry === 'transmission' && <label title="Pixels wider than a step in q or angle are shared between steps. Without this, the maps and I(q) have gaps near the beam and between modules.">
              <input type="checkbox" checked={settings.pixel_splitting !== 1} onChange={(e) => setOption('pixel_splitting', e.target.checked ? undefined : 1)} /> Fill gaps between pixels</label>}
            <GeometryOptions
              settings={settings}
              geometry={geometry}
              update={(v) => setJson(JSON.stringify(v, null, 2))}
              notify={notify}
            />
            {[
              'dezinger_threshold',
              'dezinger_kernel',
              ...(geometry === 'grazing' ? ['pixel_splitting'] : []),
              'waxs_beam_col_per_arc_deg',
              ...(geometry === 'grazing'
                ? ['incident_angle_deg', 'theta_offset', 'beamstop_max_abs_arc_deg']
                : [
                    'saxs_distance_delta_mm',
                    'saxs_q_cutoff',
                    'saxs_agbh_ring_order',
                    'saxs_q_margin_fraction',
                  ]),
            ].map((k) => (
              <label key={k}>
                {k.replaceAll('_', ' ')}{' '}
                <input
                  type="number"
                  step="any"
                  value={settings[k] ?? ''}
                  onChange={(e) =>
                    setOption(k, e.target.value === '' ? undefined : +e.target.value)
                  }
                />
              </label>
            ))}
            {geometry === 'transmission' &&
              ['solid_angle_correction', 'cache_geometry'].map((k) => (
                <label key={k}>
                  <input
                    type="checkbox"
                    checked={settings[k] ?? true}
                    onChange={(e) => setOption(k, e.target.checked)}
                  />
                  {k.replaceAll('_', ' ')}
                </label>
              ))}
            <button onClick={() => setJson('{}')}>Reset reduction settings</button>
          </>
        )}
        <p>
          JSON keyword options for smi-tiled. Leave empty defaults as <code>{'{}'}</code>.
        </p>
        <textarea rows="7" value={json} onChange={(e) => setJson(e.target.value)} />
        <p>
          Transmission example:{' '}
          <code>
            {'{"n_q":3000,"n_chi":360,"peak_fits":[{"name":"peak","q_min":1.0,"q_max":1.2}]}'}
          </code>
        </p>
      </details>
      <details>
        <summary>Reduction cache</summary>
        <button onClick={() => cacheAction()}>Inspect cache</button>
        {cache && (
          <>
            <pre>{JSON.stringify(cache, null, 2)}</pre>
            <button onClick={() => cacheAction('geometry')}>Clear geometry cache</button>
            <button onClick={() => cacheAction('disk')}>Clear Finch disk cache</button>
          </>
        )}
      </details>
      {Object.keys(masks).length > 0 && (
        <p>
          Custom masks: {Object.keys(masks).join(', ')}{' '}
          <button onClick={() => setMasks({})}>Restore default masks</button>
        </p>
      )}
      {scanAxes?.axes.length > 0 && (
        <fieldset className="actions">
          <legend>What the joined curve and maps hold</legend>
          <p>
            This scan varies: {scanAxes.axes.map((a) => a.label.toLowerCase()).join(', ')}. The joined curve and maps hold one value of
            {scanAxes.axes.length > 1 ? ' each' : ' it'}; WAXS arc angles are always joined, and every image keeps its own curve. Choose,
            then process. A batch uses the same choice for each scan.
          </p>
          {scanAxes.axes.map((a) => (
            <Select
              key={a.name}
              label={a.label}
              value={String(picks[a.name] ?? a.first)}
              options={[...a.values.map((v) => [String(v), `${+v.toPrecision(6)}${a.unit === '°' ? a.unit : a.unit ? ' ' + a.unit : ''}`]), ['all', 'average of all']]}
              set={(v) => setPicks({ ...picks, [a.name]: v === 'all' ? 'all' : Number(v) })}
            />
          ))}
        </fieldset>
      )}
      <button disabled={!settings} onClick={() => process(false)}>
        Process primary scan
      </button>{' '}
      <button onClick={() => process(true)}>Batch process {uids.length} selected</button>
      {uids.length > 1 && <button onClick={() => setTile(!tile)}>Compare reduced maps</button>}
      <ProcessTime uids={uids} />
      {tile && (
        <>
          <ErrorText value={gallery.error} />
          <div className="image-grid">
            {Object.entries(gallery.result || {})
              .filter(([, v]) => v)
              .map(([id, { x, y, z, name }]) => (
                <ProcessedMap
                  key={id}
                  x={x}
                  y={y}
                  z={z}
                  title={`${scanLabel(id)} · ${name}`}
                  xlabel={name === 'qxy / qz' ? 'qxy (nm⁻¹)' : 'q (nm⁻¹)'}
                  ylabel={name === 'qxy / qz' ? 'qz (nm⁻¹)' : 'χ (°)'}
                  source={{ uid: id, name, frame: null, rev }}
                />
              ))}
          </div>
        </>
      )}
      <label>
        <input type="checkbox" checked={skip} onChange={(e) => setSkip(e.target.checked)} />
        Skip previously processed scans this session
      </label>
      <label>
        <input
          type="checkbox"
          checked={skipCollected}
          onChange={(e) => setSkipCollected(e.target.checked)}
        />
        Skip collection members in batch
      </label>
      <label>
        <input type="checkbox" checked={stage} onChange={(e) => setStage(e.target.checked)} />
        Stage completed batch results in collection
      </label>
      <button
        onClick={() =>
          request('clear-history')
            .then(() => notify('Processed history cleared.'))
            .catch((e) => notify(e.message))
        }
      >
        Clear processed history
      </button>
      <p>To export a completed reduction, open Export.</p>
      <ErrorText value={data.error} />
      {data.error && frame !== '' && <button onClick={() => setFrame('')}>Return to merged</button>}
      {data.result && (
        <>
          <Waterfall uid={uid} rev={rev} />
          <ResultPlots
            raw={raw}
            setRaw={setRaw}
            source={{ uid, frame: data.displayed.frame, rev }}
            data={data.result}
            frames={{
              count: data.result.frame_count,
              value: frame === '' ? -1 : Number(frame),
              displayed: data.displayed.frame ?? -1,
              set: (i) => setFrame(i < 0 ? '' : String(i)),
              text: frame === '' ? (data.result.merged ? `Merged: ${data.result.merged}` : '') : scanAxes?.labels?.[frame] || '',
            }}
            settings={settings}
            onBand={(name, band, s) => {
              if (!settings) return;
              if (band === 'Calibration window') {
                setWindowQ([Math.min(s.x0, s.x1), Math.max(s.x0, s.x1)]);
                setFit(null);
                return;
              }
              if (band === 'Peak range') {
                const defs = settings.peak_fits || [];
                setOption('peak_fits', [
                  ...defs,
                  {
                    name: `Peak ${defs.length + 1}`,
                    q_min: Math.min(s.x0, s.x1),
                    q_max: Math.max(s.x0, s.x1),
                    model: 'gaussian',
                    link: 'independent',
                    baseline: 'linear',
                    bg_factor: 2,
                  },
                ]);
              } else {
                const h = band === 'Horizontal',
                  a = h ? s.y0 : s.x0,
                  b = h ? s.y1 : s.x1;
                const target = {
                  'q / chi': 'merged_qchi',
                  'qxy / qz': 'qxy_qz',
                  saxs: 'saxs_qchi',
                  waxs: 'waxs_qchi',
                }[name];
                if (target)
                  setOption('line_cuts', [
                    ...(settings.line_cuts || []),
                    { kind: h ? 'h' : 'v', center: (a + b) / 2, width: Math.abs(b - a), target },
                  ]);
              }
            }}
          />
          {settings && (
            <details open={Boolean(settings.peak_fits?.length || settings.line_cuts?.length)}>
              <summary>Edit analysis bands</summary>
              <p>
                Use Add to recipe on a horizontal or vertical cut, or edit the definitions below.
                Apply to the existing result without repeating detector integration.
              </p>
              {['peak_fits', 'line_cuts'].map((k) => (
                <div key={k}>
                  {(settings[k] || []).map((obj, i) => (
                    <fieldset key={i}>
                      <legend>
                        {k === 'peak_fits' ? 'Peak' : 'Cut'} {i + 1}
                      </legend>
                      {Object.entries(obj).map(([field, v]) => {
                        const change = (next) =>
                          setOption(
                            k,
                            settings[k].map((o, j) => (j === i ? { ...obj, [field]: next } : o)),
                          );
                        const choices = {
                          model: ['gaussian', 'lorentzian'],
                          link: ['independent', 'tracked', 'linked'],
                          baseline: ['linear', 'none'],
                          kind: ['h', 'v'],
                        }[field];
                        return choices ? (
                          <Select
                            key={field}
                            label={field}
                            value={v}
                            options={choices}
                            set={change}
                          />
                        ) : (
                          <label key={field}>
                            {field}{' '}
                            <input
                              value={v}
                              type={typeof v === 'number' ? 'number' : 'text'}
                              step="any"
                              onChange={(e) =>
                                change(typeof v === 'number' ? +e.target.value : e.target.value)
                              }
                            />
                          </label>
                        );
                      })}
                      <button
                        onClick={() =>
                          setOption(
                            k,
                            settings[k].filter((_, j) => j !== i),
                          )
                        }
                      >
                        Remove band
                      </button>
                    </fieldset>
                  ))}
                </div>
              ))}
              <button
                disabled={!settings.peak_fits?.length && settings.line_cuts === undefined}
                onClick={() =>
                  start('analyze', {
                    uid,
                    ...(settings.peak_fits?.length ? { peak_fits: settings.peak_fits } : {}),
                    ...(settings.line_cuts ? { line_cuts: settings.line_cuts } : {}),
                  })
                }
              >
                Apply cuts and peak fits
              </button>
              <button
                onClick={() =>
                  localStorage.setItem(
                    'smi.bands',
                    JSON.stringify({
                      peak_fits: settings.peak_fits,
                      line_cuts: settings.line_cuts,
                    }),
                  )
                }
              >
                Save band definitions in this browser
              </button>
              <button
                onClick={() => {
                  const s = localStorage.getItem('smi.bands');
                  if (s) setJson(JSON.stringify({ ...settings, ...JSON.parse(s) }, null, 2));
                  else notify('No saved bands');
                }}
              >
                Reuse saved bands
              </button>
            </details>
          )}
          {!!Object.keys(data.result.curves).length && (
            <button onClick={() => setCompare(!compare)}>Compare I(q) curves</button>
          )}
          {compare && <CompareIQ uids={uids} rev={rev} />}
          {data.result.derived['peak fits'] && (
            <>
              <button onClick={() => showPeaks(!peaks)}>{peaks ? 'Hide' : 'Show'} peak maps</button>
              {peaks && (
                <PeakMaps
                  uid={uid}
                  stream="primary"
                  ds={data.result.derived['peak fits']}
                  rev={rev}
                />
              )}
            </>
          )}
          <button onClick={() => add(uid)}>Add to collection</button>
          <details>
            <summary>Ring calibration</summary>
            {windowQ && (
              <p>
                Single-ring window: {windowQ.join(' – ')} nm⁻¹ (nearest reference reflection).{' '}
                <button
                  onClick={() => {
                    setWindowQ(null);
                    setFit(null);
                  }}
                >
                  Use selected ring instead
                </button>
              </p>
            )}
            <form onSubmit={calibrate} onChange={() => setFit(null)}>
              <Select
                label="Detector"
                value={detector}
                set={setDetector}
                options={['saxs', 'waxs']}
              />
              <Select
                label="Standard"
                value={chosen || ''}
                set={setStandard}
                options={Object.keys(standards)}
              />
              <label>
                Ring{' '}
                <select name="order">
                  {Object.entries(standards[chosen] || {}).map(([label, n]) => (
                    <option key={n} value={n}>
                      {label}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Joint fit ring indices (optional, comma-separated)
                <input name="orders" placeholder="1,2,3" />
              </label>
              {[
                ['half_width', 'Fit half-width (nm⁻¹)', 0.15],
                ['wavelength', 'Wavelength (nm)', ''],
                ['distance', 'Distance (mm)', ''],
                ['pixel', 'Pixel size (mm)', 0.172],
                ['chi_min', 'Minimum χ (°)', -180],
                ['chi_max', 'Maximum χ (°)', 180],
                ['snr_threshold', 'Minimum SNR', 3],
                ['bg_order', 'Background polynomial order', 1],
              ].map(([key, label, val]) => (
                <label key={key}>
                  {label}
                  <input
                    type="number"
                    name={key}
                    step="any"
                    min={key.startsWith('chi_') ? -360 : key === 'bg_order' ? 0 : 0.000001}
                    required
                    defaultValue={val}
                  />
                </label>
              ))}
              <button>Fit ring</button>
            </form>
            {fit && (
              <>
                <Plot
                  traces={(fit.observations || []).flatMap((o) => [
                    { x: o.q, y: o.chi, name: `Ring ${o.order}: accepted`, mode: 'markers' },
                    {
                      x: o.chi.map(
                        (c) =>
                          o.center +
                          fit.A_r * Math.sin((c * Math.PI) / 180) +
                          fit.A_c * Math.cos((c * Math.PI) / 180),
                      ),
                      y: o.chi,
                      name: `Ring ${o.order}: fit`,
                      mode: 'lines',
                    },
                  ])}
                  layout={{
                    xaxis: { title: { text: 'q (nm⁻¹)' } },
                    yaxis: { title: { text: 'χ (°)' } },
                  }}
                />
                <pre>
                  {JSON.stringify(
                    Object.fromEntries(Object.entries(fit).filter(([k]) => k !== 'observations')),
                    null,
                    2,
                  )}
                </pre>
                <button disabled={!settings || !defaults} onClick={applyFit}>
                  Add fitted offsets to Process
                </button>
              </>
            )}
          </details>
          <Tree name="Parameters used for displayed result" value={data.result.parameters} />
          {data.result.resolved && <Tree name="Resolved geometry" value={data.result.resolved} />}
        </>
      )}
    </>
  );
}

function ResultPlots({ data, frames, onBand, settings, source, raw, setRaw }) {
  const [power, setPower] = useState(0),
    [logX, setLogX] = useState(false),
    [logY, setLogY] = useState(false);
  const traces = Object.entries(data.curves).map(([name, line]) => ({
    x: line.x,
    y: line.y.map((v, i) => (v == null ? null : v * Math.pow(line.x[i], power))),
    name,
    type: 'scatter',
    mode: 'lines',
  }));
  return (
    <>
      {frames?.count > 0 && (!data.map_frames || !Object.keys(data.maps).some(name => name !== 'q / frame')) && (
        <>
          <FrameStrip {...frames} label={data.map_frames ? 'Frame' : 'I(q) frame'} />
          {!data.map_frames && <small>Only 1D frames are available. The maps show the full reduction.</small>}
        </>
      )}
      {traces.length > 0 && (
        <>
          {setRaw && frames?.count > 1 && source.frame == null && (
            <fieldset className="splice">
              <legend>I(q) curve</legend>
              <label><input type="radio" name="splice" checked={!raw} onChange={() => setRaw(false)} /> spliced: the images joined into one curve</label>
              <label><input type="radio" name="splice" checked={Boolean(raw)} onChange={() => setRaw(true)} /> the single images, not spliced</label>
            </fieldset>
          )}
          <label>
            q exponent{' '}
            <input
              type="number"
              step="any"
              value={power}
              onChange={(e) => setPower(+e.target.value)}
            />
          </label>
          <label>
            <input type="checkbox" checked={logX} onChange={(e) => setLogX(e.target.checked)} />
            Log q
          </label>
          <label>
            <input type="checkbox" checked={logY} onChange={(e) => setLogY(e.target.checked)} />
            Log I
          </label>
          <Plot
            traces={traces}
            layout={{
              xaxis: { type: logX ? 'log' : 'linear', title: { text: 'q (nm⁻¹)' } },
              yaxis: { type: logY ? 'log' : 'linear', title: { text: power ? `I(q) × q^${power}` : 'I(q)' } },
            }}
          />
        </>
      )}
      {Object.entries(data.maps).map(([name, { x, y, z }]) => (
        <ProcessedMap
          key={`${source.uid}/${name}/${source.rev}`}
          x={x}
          y={y}
          z={z}
          title={name}
          source={{ ...source, name, frame: data.map_frames ? source.frame : null }}
          frames={data.map_frames && name !== 'q / frame' ? frames : null}
          xlabel={name === 'qxy / qz' ? 'qxy (nm⁻¹)' : 'q (nm⁻¹)'}
          ylabel={name === 'qxy / qz' ? 'qz (nm⁻¹)' : name === 'q / frame' ? 'Frame' : 'χ (°)'}
          rangeTool={
            !onBand ? null : name === 'q / frame' ? 'Peak range' : name === 'q / chi' ? 'Calibration window' : null
          }
          onBand={onBand && ((kind, s) => onBand(name, kind, s))}
          layout={{
            title: { text: name },
            shapes:
              name === 'q / frame'
                ? (settings?.peak_fits || []).map((p) => ({
                    type: 'rect',
                    x0: p.q_min,
                    x1: p.q_max,
                    yref: 'paper',
                    y0: 0,
                    y1: 1,
                    fillcolor: '#105c78',
                    opacity: 0.25,
                  }))
                : (settings?.line_cuts || [])
                    .filter(
                      (c) =>
                        (c.target || 'merged_qchi') ===
                        {
                          'q / chi': 'merged_qchi',
                          'qxy / qz': 'qxy_qz',
                          saxs: 'saxs_qchi',
                          waxs: 'waxs_qchi',
                        }[name],
                    )
                    .map((c) => ({
                      type: 'rect',
                      ...(c.kind === 'h'
                        ? {
                            xref: 'paper',
                            x0: 0,
                            x1: 1,
                            y0: c.center - c.width / 2,
                            y1: c.center + c.width / 2,
                          }
                        : {
                            yref: 'paper',
                            y0: 0,
                            y1: 1,
                            x0: c.center - c.width / 2,
                            x1: c.center + c.width / 2,
                          }),
                      fillcolor: '#105c78',
                      opacity: 0.25,
                    })),
          }}
        />
      ))}
      {Object.entries(data.derived).map(([k, v]) =>
        v.data_vars?.intensity ? (
          <Plot
            key={k}
            traces={[
              {
                x: v.coords[v.attrs.axis_label]?.data,
                y: v.data_vars.intensity.data,
                type: 'scatter',
                mode: 'lines',
              },
            ]}
            layout={{ title: { text: k }, xaxis: { title: { text: v.attrs.axis_label } } }}
          />
        ) : (
          <Tree key={k} name={k} value={v} />
        ),
      )}
    </>
  );
}

export function TiledExport({ uids, start, rev, busy }) {
  const preview = useData('tiled-export-preview', { uids }, rev);
  const ready = preview.result?.has_writer && !preview.result.unavailable.length;
  return <>
    <h3>Publish to smi/processed</h3>
    <p>Export creates a new revision for each selected scan, with the access tags of its source run.</p>
    <ul>{uids.map(uid => <li key={uid}><code>smi/processed/{uid}</code></li>)}</ul>
    <ErrorText value={preview.error} />
    {preview.result && !preview.result.has_writer && <p>{preview.result.compatible ? 'Export requires the SMI writing workstation.' : 'This smi-tiled checkout lacks the workstation publishing API.'}</p>}
    {!!preview.result?.unavailable.length && <p>Process these scans in transmission geometry in this session first: {preview.result.unavailable.join(', ')}</p>}
    <button disabled={!ready || preview.loading || busy} onClick={() => {
      if (window.confirm(`Publish new revisions for ${uids.length} selected scan(s) to smi/processed?`))
        start('tiled-export', { uids, confirm: true });
    }}>Publish to Tiled</button>
  </>;
}

export function Published({ uid, revisions, signedIn }) {
  const [choice, setChoice] = useState('');
  const rows = revisions.result || [];
  const id = row => [...row.group, row.revision].join('/');
  const selected = rows.find(row => id(row) === choice) || rows[0];
  if (!signedIn) return <p>Log in to read data (top right) to browse published reductions.</p>;
  if (!selected) return revisions.error ? <ErrorText value={revisions.error} /> :
    <p>{revisions.loading ? 'Checking smi/processed…' : 'No published reduction for this scan.'}</p>;
  return <>
    <label>Published revision <select aria-label="Published revision" value={id(selected)} onChange={e => setChoice(e.target.value)}>
      {rows.map((row, i) => <option key={id(row)} value={id(row)}>
        {row.timestamp} · {row.revision.slice(0, 8)}{i === 0 ? ' (latest)' : ''}
      </option>)}
    </select></label>
    <PublishedResult key={id(selected)} uid={uid} group={selected.group} revision={selected.revision} />
  </>;
}

function PublishedResult({ uid, group, revision }) {
  const [frame, setFrame] = useState(-1);
  const selection = { uid, group, revision };
  const response = useFrameData('published-products', selection, { frame: frame < 0 ? null : frame }, revision);
  const displayed = response.displayed.frame;
  return <>
    <ErrorText value={response.error} />
    {response.error && frame >= 0 && <button onClick={() => setFrame(-1)}>Return to merged</button>}
    {!response.result && response.loading && <p>Loading published data…</p>}
    {response.result && <>
      <ResultPlots data={response.result}
        source={{ ...selection, frame: displayed, profileAction: 'published-profile', rev: revision }}
        frames={{ count: response.result.frames, value: frame, displayed: displayed ?? -1, set: setFrame }} />
      <Tree name="Publication metadata" value={response.result.metadata} />
      <p>Stored products: {response.result.products.join(', ')}</p>
    </>}
  </>;
}

const FORMATS = { h5: 'HDF5 (everything)', raw: 'Raw images', csv_scalars: 'Table of readings (CSV)', csv_baseline: 'Positions before and after (CSV)', csv_iq: 'I(q), spliced (CSV)', csv_iq_images: 'I(q) of the single images, not spliced (CSV)', metadata_txt: 'Metadata (text)',
  png_iq: 'I(q) plot (PNG)', png_2d: '2D pictures (PNG)', png_peaks: 'Peak plots (PNG)', png_linecuts: 'Line cuts (PNG)' };

export function Export({ uids, stream, collection = false, labels, notify, reduce, start }) {
  const options = collection
    ? ['h5', 'csv_iq', 'png_iq']
    : [
        'h5',
        'raw',
        'csv_scalars',
        'csv_baseline',
        'csv_iq',
        'csv_iq_images',
        'metadata_txt',
        'png_iq',
        'png_2d',
        'png_peaks',
        'png_linecuts',
      ];
  const [formats, setFormats] = useState(['h5']),
    [busy, setBusy] = useState(false);
  const [directory, setDirectory] = useState(''),
    [written, setWritten] = useState('');
  const [confirmation, setConfirmation] = useState(''),
    [subdirectory, setSubdir] = useState(''),
    [basename, setBasename] = useState(collection ? 'collection' : '{sample_name}_{scan_id}'),
    [fields, setFields] = useState(''),
    [sections, setSections] = useState([
      'metadata',
      'primary',
      'baseline_config',
      'processed_iq',
      'processed_qchi',
      'peakfit',
    ]);
  const sectionNames = [
    'metadata',
    'primary',
    'baseline_config',
    'processed_iq',
    'processed_qchi',
    'peakfit',
  ];
  const [oneGrid, setOneGrid] = useState(false), [saved, setSaved] = useState('');
  const [autoNames, setAutoNames] = useState(false),
    [peakParam, setPeakParam] = useState('area');
  const output = {
    basename,
    auto_names: autoNames,
    ...(collection && oneGrid ? { common_grid: true } : {}),
    peak_param: peakParam,
    frame_fields: fields
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean),
    sections: formats.includes('raw') ? [...sections, 'raw_images'] : sections,
  };
  const args = { uids, stream, formats, labels, output, subdirectory, combined: collection };
  useEffect(() => {
    setDirectory('');
    setWritten('');
    setConfirmation('');
  }, [JSON.stringify([args, reduce])]);
  async function proposal() {
    setBusy(true);
    try {
      if (!directory) {
        const preview = await request('export-preview', args);
        setDirectory(preview.directory);
        setConfirmation(preview.confirmation);
        return;
      }
      if (reduce) await start('reduce', { ...args, ...reduce, directory, confirmation });
      else {
        const result = await request(collection ? 'collection-export' : 'export', {
          ...args,
          directory,
          confirmation,
        });
        setWritten(result.directory);
      }
      setDirectory('');
    } catch (e) {
      notify(e.message);
    } finally {
      setBusy(false);
    }
  }
  async function save() {
    setBusy(true);
    setSaved('');
    try {
      const blob = await request(collection ? 'collection-export' : 'export', args);
      download(blob, 'smi-scans.zip');
      setSaved(`Saved smi-scans.zip (${(blob.size / 1e6).toFixed(1)} MB) in the downloads of this browser.`);
    } catch (e) {
      notify(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <h3>What to save</h3>
      <p>{uids.length} selected scan(s). Choose the contents here, then where to put them below.</p>
      <label>
        Filename prefix <input value={basename} onChange={(e) => setBasename(e.target.value)} />
      </label>
      {collection && (<>
        <label title="Scans at different energies or detector distances have different q values. One text table: each scan keeps its own range, and nothing is added outside it.">
          <input type="checkbox" checked={oneGrid} onChange={(e) => setOneGrid(e.target.checked)} /> One q grid for all scans (a text table instead of the formats below)
        </label>
        <label>
          <input
            type="checkbox"
            checked={autoNames}
            onChange={(e) => setAutoNames(e.target.checked)}
          />
          Use shared sample name parts for basename and distinct parts for scan labels
        </label>
      </>)}
      {formats.includes('png_peaks') && (
        <Select
          label="Peak plot quantity"
          value={peakParam}
          set={setPeakParam}
          options={['area', 'amplitude', 'center', 'fwhm']}
        />
      )}
      {!collection && (
        <details>
          <summary>HDF5 contents and frame labels</summary>
          {sectionNames.map((k) => (
            <label key={k}>
              <input
                type="checkbox"
                checked={sections.includes(k)}
                onChange={() =>
                  setSections(
                    sections.includes(k) ? sections.filter((s) => s !== k) : [...sections, k],
                  )
                }
              />
              {k}
            </label>
          ))}
          <label>
            Frame labels (up to three scalar fields, comma-separated){' '}
            <input value={fields} onChange={(e) => setFields(e.target.value)} />
          </label>
        </details>
      )}
      {options.map((k) => (
        <label key={k}>
          <input
            type="checkbox"
            checked={formats.includes(k)}
            onChange={() =>
              setFormats(formats.includes(k) ? formats.filter((v) => v !== k) : [...formats, k])
            }
          />
          {FORMATS[k] || k}
        </label>
      ))}
      {!reduce && (
        <>
          <h3>Download to this computer</h3>
          <p>One ZIP file in the downloads of this browser. Nothing is written to the proposal.</p>
          <button disabled={busy || !formats.length || !uids.length} onClick={save}>
            {busy ? 'Preparing…' : 'Download ZIP'}
          </button>
          {saved && <small role="status">{saved}</small>}
        </>
      )}
      <details>
        <summary>Write to the proposal folder</summary>
        <p>
          A new folder is made in the proposal's analysis folder, which only the person who started Finch can
          write to. You see its name before anything is written.
        </p>
        <label>
          Subfolder (empty = the project's analysis folder){' '}
          <input value={subdirectory} onChange={(e) => setSubdir(e.target.value)} />
        </label>
        <button disabled={busy || !formats.length || !uids.length} onClick={proposal}>
          {directory
            ? reduce
              ? 'Confirm batch reduction and export'
              : 'Write new export folder'
            : 'Show where it would go'}
        </button>
        {directory && (
          <p>
            New folder: <code>{directory}/smi-&lt;unique id&gt;</code>. Prefix: {basename}. Scans:{' '}
            {uids.join(', ')}. Formats: {formats.join(', ')}.{' '}
            {autoNames ? 'Combined names are derived from sample metadata.' : ''}
          </p>
        )}
        {written && (
          <p>
            Written: <code>{written}</code>
          </p>
        )}
      </details>
    </>
  );
}

export function Collection({ items, setItems, rev, notify }) {
  const [pinned, setPinned] = useState(false),
    [hidden, setHidden] = useState([]);
  const [labels, setLabels] = useState(''),
    [loadLabels, setLoadLabels] = useState(false);
  const summary = useData(
    items.length && loadLabels ? 'collection-summary' : null,
    { uids: items.map((i) => i.uid) },
    rev,
  );
  const fields = [...new Set(Object.values(summary.result || {}).flatMap(Object.keys))].sort();
  function applyLabels(k) {
    setLabels(k);
    if (k)
      setItems(
        items.map((item) => ({
          ...item,
          label: String(summary.result?.[item.uid]?.[k] ?? item.uid),
        })),
      );
  }
  const visible = items.filter((i) => !pinned || i.pin),
    compared = visible.filter((i) => !hidden.includes(i.uid));
  const data = useData(
    compared.length ? 'overlay' : null,
    { uids: compared.map((i) => i.uid) },
    rev,
  );
  return (
    <>
      <label>
        <input type="checkbox" checked={pinned} onChange={(e) => setPinned(e.target.checked)} />
        Pinned only
      </label>
      <button disabled={!items.length} onClick={() => setLoadLabels(!loadLabels)}>
        Review scan details and label fields
      </button>
      {loadLabels && (
        <>
          <ErrorText value={summary.error} />
          <Select
            label="Label by metadata or scalar"
            options={['', ...fields]}
            value={labels}
            set={applyLabels}
          />
          <Table
            rows={visible.map((i) => {
              const s = summary.result?.[i.uid] || {};
              return {
                scan: s.scan_id,
                sample: s.sample_name,
                plan: s.plan_name,
                detectors: s.detectors,
                geometry: s.geometry,
                uid: i.uid,
              };
            })}
          />
        </>
      )}
      <ul>
        {visible.map((item) => (
          <li key={item.uid}>
            <label>
              <input
                type="checkbox"
                checked={!hidden.includes(item.uid)}
                onChange={() =>
                  setHidden(
                    hidden.includes(item.uid)
                      ? hidden.filter((u) => u !== item.uid)
                      : [...hidden, item.uid],
                  )
                }
              />
              Compare
            </label>
            <label>
              Label{' '}
              <input
                value={item.label}
                onChange={(e) =>
                  setItems(items.map((i) => (i === item ? { ...i, label: e.target.value } : i)))
                }
              />
            </label>
            <button
              onClick={() => setItems(items.map((i) => (i === item ? { ...i, pin: !i.pin } : i)))}
            >
              {item.pin ? 'Unpin' : 'Pin'}
            </button>
            <button disabled={item.pin} onClick={() => setItems(items.filter((i) => i !== item))}>
              Remove
            </button>
          </li>
        ))}
      </ul>
      <button onClick={() => setItems(items.filter((i) => i.pin))}>Clear unpinned</button>
      <ErrorText value={data.error} />
      {data.result && (
        <Plot
          traces={compared
            .filter((i) => data.result[i.uid])
            .map((i) => ({ ...data.result[i.uid], name: i.label, type: 'scatter', mode: 'lines' }))}
          layout={{ xaxis: { title: { text: 'q (nm⁻¹)' } } }}
        />
      )}
      <Export
        collection
        uids={items.map((i) => i.uid)}
        labels={items.map((i) => i.label)}
        stream="primary"
        notify={notify}
      />
      {!!items.length && (
        <details>
          <summary>Export individual collection members</summary>
          <Export uids={items.map((i) => i.uid)} stream="primary" notify={notify} />
        </details>
      )}
    </>
  );
}
