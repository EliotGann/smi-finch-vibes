import React, { useRef, useState } from 'react';
import { boxView, useWheelZoom } from './imageView';
import { mapPointer } from './mapPointer';
import { download, ErrorText, Plot, request, Select, useData } from './ui';

// Takes the mouse before Plotly does. Positions come from the current axes, so zoom and display
// decimation do not change the source pixel coordinates used for measurements.
export function GestureCanvas({ tool = 'Inspect', onSelection, view, full, onNavigate, onCursor, onPick, children }) {
  const active = useRef(null);
  const [draft, setDraft] = useState(null);
  function location(e, element = e.currentTarget) {
    const p = mapPointer(e, element);
    if (!p) return null;
    const r = element.getBoundingClientRect();
    return { ...p, sx: e.clientX - r.left, sy: e.clientY - r.top };
  }
  const node = useWheelZoom(location, view, full, onNavigate);
  function modeOf(e) {
    if (e.shiftKey && onCursor) return 'Cursor';
    if (e.ctrlKey || e.metaKey) return onSelection ? 'Line profile' : null;
    if (tool !== 'Inspect') return onSelection ? tool : null;
    // Another drag mode chosen in Plotly's own bar, such as panning, stays with Plotly
    const drag = e.currentTarget.querySelector('.js-plotly-plot')?._fullLayout?.dragmode;
    return onNavigate && drag === 'zoom' ? 'Zoom' : null;
  }
  function down(e) {
    if (!e.isPrimary || e.button !== 0 || e.target.closest('.modebar')) return;
    const mode = modeOf(e);
    if (!['Cursor', 'Zoom', 'Line profile', 'Rectangle ROI', 'Mask polygon'].includes(mode)) return;
    const start = location(e);
    if (!start?.inside) return;
    e.preventDefault();
    e.stopPropagation();
    e.currentTarget.setPointerCapture(e.pointerId);
    active.current = { mode, start, id: e.pointerId };
  }
  function clear() {
    active.current = null;
    setDraft(null);
  }
  function move(e) {
    if (active.current?.id !== e.pointerId || active.current.mode === 'Cursor') return;
    const end = location(e);
    if (end) setDraft({ ...active.current, end });
  }
  function up(e) {
    if (active.current?.id !== e.pointerId) return;
    const { mode, start } = active.current,
      end = location(e);
    clear();
    if (!end) return;
    const dragged = Math.hypot(end.sx - start.sx, end.sy - start.sy) >= 4;
    if (mode === 'Cursor') onCursor([end.x, end.y]);
    else if (mode === 'Zoom') {
      const box = dragged && full && boxView(start, end, full);
      if (box) onNavigate(box);
      else if (!dragged) onPick?.([end.x, end.y]);
    } else onSelection(mode, start, end, dragged);
  }
  return (
    <div
      ref={node}
      className={'gesture-canvas' + (onSelection && tool !== 'Inspect' ? ' measuring' : '')}
      onPointerDownCapture={down}
      onPointerMove={move}
      onPointerUp={up}
      onLostPointerCapture={clear}
      onPointerCancel={clear}
      onDoubleClick={(e) => {
        if (tool === 'Inspect' && !e.shiftKey && !e.ctrlKey && !e.target.closest('.modebar')) onNavigate?.(null);
      }}
    >
      {children}
      {draft && (
        <svg className="gesture-preview" aria-hidden="true">
          {['Rectangle ROI', 'Zoom'].includes(draft.mode) ? (
            <rect
              x={Math.min(draft.start.sx, draft.end.sx)}
              y={Math.min(draft.start.sy, draft.end.sy)}
              width={Math.abs(draft.end.sx - draft.start.sx)}
              height={Math.abs(draft.end.sy - draft.start.sy)}
            />
          ) : (
            <line x1={draft.start.sx} y1={draft.start.sy} x2={draft.end.sx} y2={draft.end.sy} />
          )}
        </svg>
      )}
    </div>
  );
}

function saveCsv(name, columns, rows) {
  const quote = (value) => `"${String(value ?? '').replaceAll('"', '""')}"`;
  download(
    new Blob([[columns, ...rows].map((row) => row.map(quote).join(',')).join('\n')], {
      type: 'text/csv',
    }),
    name,
  );
}

export function PixelSummary({ data, label }) {
  if (!data?.stats) return <p>Waiting for pixel measurements…</p>;
  const { stats, histogram } = data;
  return (
    <>
      <h4>{label}</h4>
      <p>
        {Object.entries(stats)
          .map(([key, value]) => `${key}: ${value == null ? '—' : Number(value.toPrecision(6))}`)
          .join(' · ')}
      </p>
      {histogram.x.length > 0 && (
        <Plot
          traces={[{ type: 'bar', ...histogram }]}
          layout={{
            height: 235,
            xaxis: { title: { text: 'Pixel intensity (counts)' } },
            yaxis: { title: { text: 'Pixels' } },
          }}
        />
      )}
      <button
        onClick={() =>
          saveCsv(
            'pixel-histogram.csv',
            ['bin_center', 'pixels'],
            histogram.x.map((x, i) => [x, histogram.y[i]]),
          )
        }
      >
        Save histogram CSV
      </button>
      <button
        onClick={() => saveCsv('pixel-statistics.csv', Object.keys(stats), [Object.values(stats)])}
      >
        Save statistics CSV
      </button>
    </>
  );
}

export function RoiMeasurements({ context, roi, index, columns, saved, rev, job, start }) {
  const { result, error } = useData(
    roi ? 'roi-frame' : null,
    { ...context, roi, index },
    rev,
    0,
    150,
  );
  const [stat, setStat] = useState('mean');
  if (!roi) return null;
  const prefix = `roi:${context.field}:${roi.name}:`;
  const names = Object.keys(columns).filter((key) => key.startsWith(prefix));
  const current = saved?.some((r) =>
    ['name', 'x', 'y', 'width', 'height'].every((k) => r[k] === roi[k]),
  );
  const values = current && columns[prefix + stat];
  const pooled = job?.label === 'ROI stack histogram' && job.state === 'complete' && job.result;
  const sameRegion =
    pooled &&
    Object.entries(context).every(([k, v]) => pooled[k] === v) &&
    ['name', 'x', 'y', 'width', 'height'].every((k) => pooled.roi[k] === roi[k]);
  return (
    <>
      <ErrorText value={error} />
      {!error && <PixelSummary data={result} label={`${roi.name} · frame ${index}`} />}
      {values && (
        <>
          <Select
            label="Stack statistic"
            value={stat}
            options={names.map((k) => k.slice(prefix.length))}
            set={setStat}
          />
          <Plot
            traces={[{ type: 'scatter', mode: 'lines+markers', x: columns.frame, y: values }]}
            layout={{
              height: 220,
              xaxis: { title: { text: 'Frame' } },
              yaxis: { title: { text: stat } },
            }}
          />
          <button
            onClick={() =>
              saveCsv(
                'roi-stack.csv',
                ['frame', ...names],
                values.map((_, i) => [columns.frame?.[i] ?? i, ...names.map((k) => columns[k][i])]),
              )
            }
          >
            Save stack statistics CSV
          </button>
          <button
            disabled={job?.state === 'running'}
            onClick={() => start('roi-stack-histogram', { ...context, roi })}
          >
            Calculate stack histogram
          </button>
          {sameRegion && (
            <>
              <h4>{roi.name} · stack histogram</h4>
              <small>
                {pooled.frames} frames · {pooled.failed.length} unavailable
              </small>
              <Plot
                traces={[{ type: 'bar', ...pooled.histogram }]}
                layout={{
                  height: 235,
                  xaxis: { title: { text: 'Pixel intensity (counts)' } },
                  yaxis: { title: { text: 'Pixels across frames' } },
                }}
              />
              <button
                onClick={() =>
                  saveCsv(
                    'roi-stack-histogram.csv',
                    ['bin_center', 'pixels'],
                    pooled.histogram.x.map((x, i) => [x, pooled.histogram.y[i]]),
                  )
                }
              >
                Save stack histogram CSV
              </button>
            </>
          )}
        </>
      )}
    </>
  );
}

export function LineMeasurements({ context, points, width, index, visible, stack, start, busy }) {
  const [pins, setPins] = useState([]);
  const line = points.flat();
  const { result, error } = useData(
    visible && points.length === 2 ? 'profile' : null,
    { ...context, line, width, index },
    0,
    0,
    110,
  );
  if (!visible) return null;
  const traces = result ? [...pins, { ...result, name: `Frame ${index}` }] : pins;
  return (
    <>
      <p>
        {points.length === 2
          ? `(${points[0].map(Math.round).join(', ')}) → (${points[1].map(Math.round).join(', ')}) · width ${width} px`
          : 'Drag a line, or click two endpoints.'}
      </p>
      <ErrorText value={error} />
      {!!traces.length && (
        <Plot
          traces={traces.map((t) => ({ ...t, type: 'scatter', mode: 'lines' }))}
          layout={{
            height: 220,
            xaxis: { title: { text: 'Distance (px)' } },
            yaxis: { title: { text: 'Counts' } },
          }}
        />
      )}
      <button
        disabled={!result || pins.length >= 16}
        onClick={() =>
          setPins([...pins, { ...result, name: `Frame ${index} · pin ${pins.length + 1}` }])
        }
      >
        Pin profile
      </button>
      {pins.length > 0 && <button onClick={() => setPins([])}>Clear pins</button>}
      <button
        disabled={!result}
        onClick={() =>
          saveCsv(
            'line-profile.csv',
            ['distance_px', 'counts'],
            result.x.map((x, i) => [x, result.y[i]]),
          )
        }
      >
        Save profile CSV
      </button>
      <button
        disabled={!result || busy}
        onClick={() => start('profile-stack', { ...context, line, width })}
      >
        Calculate for all frames
      </button>
      {stack && <Waterfall key={stack.version} context={context} stack={stack} />}
    </>
  );
}

function Waterfall({ context, stack }) {
  const [offset, setOffset] = useState(0);
  const [saving, setSaving] = useState(false),
    [saveError, setSaveError] = useState('');
  async function saveStack() {
    setSaving(true);
    setSaveError('');
    try {
      download(
        await request('profile-stack-download', { ...context, version: stack.version }),
        'stack-line-profiles.csv',
      );
    } catch (err) {
      setSaveError(err.message);
    } finally {
      setSaving(false);
    }
  }
  const [overview, setOverview] = useState(true);
  const { result, error } = useData('profile-stack-page', {
    ...context,
    version: stack.version,
    offset,
    overview,
  });
  const finite = result?.profiles.flat().filter(Number.isFinite) || [];
  const spacing = finite.length ? (Math.max(...finite) - Math.min(...finite)) * 0.25 || 1 : 1;
  return (
    <>
      <h4>Stack waterfall</h4>
      <button disabled={saving} onClick={saveStack}>
        {saving ? 'Preparing CSV…' : 'Save all profiles CSV'}
      </button>
      <ErrorText value={saveError} />
      <label>
        Waterfall view{' '}
        <select
          value={overview ? 'overview' : 'page'}
          onChange={(e) => setOverview(e.target.value === 'overview')}
        >
          <option value="overview">Whole stack (up to 24 evenly spaced frames)</option>
          <option value="page">Every frame, in pages</option>
        </select>
      </label>
      <small>
        Line {stack.line.map((v) => Number(v.toFixed(1))).join(', ')} · {stack.width} px wide ·
        adjacent traces offset by {Number(spacing.toPrecision(3))} counts
      </small>
      <ErrorText value={error} />
      {result && (
        <>
          <Plot
            traces={result.profiles.map((row, i) => ({
              type: 'scatter',
              mode: 'lines',
              x: result.x,
              y: row.map((y) => (y == null ? null : y + i * spacing)),
              customdata: row,
              name: `Frame ${result.indices[i]}`,
              hovertemplate: '%{x:.2f} px · %{customdata} counts',
            }))}
            layout={{
              height: 320,
              showlegend: false,
              xaxis: { title: { text: 'Distance (px)' } },
              yaxis: { title: { text: 'Intensity + offset' } },
            }}
          />
          {!overview && (
            <button disabled={!offset} onClick={() => setOffset(Math.max(0, offset - 24))}>
              Previous profiles
            </button>
          )}
          <span>
            {' '}
            Frames {result.indices[0]}–{result.indices.at(-1)} · {stack.frames} calculated
          </span>
          {!overview && (
            <button
              disabled={offset + result.profiles.length >= stack.frames}
              onClick={() => setOffset(offset + result.profiles.length)}
            >
              Next profiles
            </button>
          )}
          <button
            onClick={() =>
              saveCsv(
                'waterfall-page.csv',
                ['frame', ...result.x],
                result.profiles.map((row, i) => [result.indices[i], ...row]),
              )
            }
          >
            Save displayed profiles CSV
          </button>
        </>
      )}
    </>
  );
}
