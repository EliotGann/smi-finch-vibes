import React, { useRef, useState } from 'react';
import { request as workstationRequest } from '../ui';
import ZoomView from './ZoomView';
import AddSample from './AddSample';
import PlacingBar from './PlacingBar';
import SampleMarks from './SampleMarks';
import MoveMark, { MoveBar, sameSpot } from './MoveMark';
import { hasPosition, huberMoved, poseOf } from './sampleData';
import { project, scanDraft } from './scanGeometry';

const PLACE = 'Place beam mark';

function queueStatus(state) {
  if (!state?.connected) return ['unknown', 'Disconnected'];
  if (state.worker_open === false) return ['off', 'Worker off'];
  if (state.idle) return ['ready', 'Ready'];
  if (
    ['starting_queue', 'executing_queue', 'executing_task'].includes(state.manager) ||
    state.re === 'running'
  )
    return ['running', 'Running'];
  return ['unknown', state.idle_blocker || state.manager || 'Unknown'];
}

function ScanOverlay({ draft, scope }) {
  const { x0, x1, y0, y1, cols, rows } = draft;
  const corners = [
    [x0, y0],
    [x1, y0],
    [x1, y1],
    [x0, y1],
  ].map((p) => project(scope, p));
  if (corners.some((p) => !p)) return null;
  // Bound drawing cost independently of the actual number of queued points.
  const indices = (n) =>
    Array.from({ length: Math.min(16, n) }, (_, i) =>
      Math.round((i * (n - 1)) / Math.max(1, Math.min(16, n) - 1)),
    );
  return (
    <g className="scan-footprint">
      <polygon points={corners.map((p) => p.join(',')).join(' ')} />
      {indices(rows).flatMap((j) =>
        indices(cols).map((i) => {
          const [x, y] = project(scope, [
            x0 + ((x1 - x0) * i) / Math.max(1, cols - 1),
            y0 + ((y1 - y0) * j) / Math.max(1, rows - 1),
          ]);
          return <circle key={`${i}:${j}`} cx={x} cy={y} r="2" />;
        }),
      )}
    </g>
  );
}

// Further than a readback flickers, in µm for the piezo and mm for the Huber.
export function stageMoved(before, now) {
  return ['x', 'y'].some((axis) => Math.abs(before?.[`piezo_${axis}`] - now?.[`piezo_${axis}`]) > 1
    || Math.abs(before?.[`stage_${axis}`] - now?.[`stage_${axis}`]) > 0.001);
}

export function Microscope({
  bookmarks,
  state,
  scope: status,
  framePose,
  scopeError,
  request,
  url,
  error,
  point,
  previewHint,
  motionStatus,
  preview,
  confirmMove,
  cancelMove,
  placeMark,
  placing,
}) {
  const [mode, setMode] = useState('Move'),
    [placed, setPlaced] = useState(null),
    [busy, setBusy] = useState(false),
    [notice, setNotice] = useState('');
  const [shown, setShown] = useState({ pose: null, moving: false }),
    [adding, setAdding] = useState(null);
  const typed = useRef(null);
  // Everything drawn over the image uses the stage position that image was taken at.
  const scope = status && { ...status, pose: { ...status.pose, ...shown.pose } };
  const { samples = [], holders = [], marked, setMarked, mounted } = bookmarks;
  const [width, setWidth] = useState('100'),
    [height, setHeight] = useState('100'),
    [nx, setNx] = useState('5'),
    [ny, setNy] = useState('5');
  const [detectors, setDetectors] = useState('pil2M'),
    [dims, setDims] = useState(null);
  const scanning = !['Move', PLACE].includes(mode);
  const byId = new Map(samples.map(s => [s.id, s]));
  const selected = marked.map(s => byId.get(s.id)).filter(Boolean);
  const records = samples.filter(s => s.holder_id === mounted || s.holder_id === bookmarks.selected?.holder_id || marked.some(m => m.id === s.id));
  const xyOf = (s) => (hasPosition(s) ? [poseOf(s).piezo_x, poseOf(s).piezo_y] : null);
  const onStage = holders.find((h) => h.id === mounted);
  const caps = state?.capabilities,
    allowed = caps?.plans || [];
  const aligned =
    url &&
    dims &&
    scope?.size?.every((v, i) => v === dims[i]) &&
    ['um', 'µm', 'μm'].includes(scope.units);
  const [color, label] = queueStatus(state);
  const [w, h] = dims || [1, 1];
  const saved = records.filter(hasPosition);
  const hidden = saved.length > 0 && dims && scope && (!aligned || !project(scope, [0, 0]))
    ? !scope.center ? 'Choose one beam mark to see the samples on the image.'
      : 'Samples are not shown: the image, its calibration or a stage readback is missing.' : '';
  const strayed = saved.filter((s) => s.holder_id === mounted && huberMoved(s, scope?.pose)).length;
  const drafts = [];
  let problem = '';
  if (scanning) {
    try {
      if (!aligned || !project(scope, [0, 0]))
        throw Error('Waiting for current image, calibration and position readbacks.');
      const dets = [
        ...new Set(
          detectors
            .split(',')
            .map((d) => d.trim())
            .filter(Boolean),
        ),
      ];
      if (dets.some((d) => !caps?.devices.includes(d)))
        throw Error('Choose detector names advertised by the worker.');
      if (marked.length && selected.length !== marked.length)
        throw Error('Refresh or reselect the samples.');
      for (const sample of selected.length ? selected : [null]) {
        drafts.push(
          scanDraft(
            mode,
            sample ? xyOf(sample) : placed,
            +width,
            +height,
            +nx,
            +ny,
            dets,
            scope.max_points,
            sample,
          ),
        );
      }
      if (
        drafts.some((d) => !allowed.includes(d.item.name)) ||
        !['sample_piezo_x', 'sample_piezo_y'].every((k) => caps?.devices.includes(k))
      )
        throw Error('Worker scan plan or piezo XY bindings unavailable.');
      if (
        selected.length &&
        (selected.some(s => s.holder_id !== mounted) ||
          !state.bookmark_goto_max_um ||
          !state.bookmarks_enabled ||
          !allowed.includes('load_sample') ||
          state.ignore_failures !== false)
      )
        throw Error(
          'Sample scans need the verified mounted holder, enabled bounded recall and a queue that stops on failure.',
        );
      if (selected.some((s) => !Number.isFinite(poseOf(s)?.piezo_z)))
        throw Error('Sample recall needs a recorded lab-frame Z.');
    } catch (e) {
      problem = e.message;
    }
  }
  async function enqueue(items) {
    if (busy || !state?.connected || !items.length || items.some((i) => !allowed.includes(i.name)))
      return;
    if (
      !window.confirm(
        `Add to the shared queue? Autostart may run these immediately.\n${JSON.stringify(items, null, 2)}`,
      )
    )
      return;
    setBusy(true);
    try {
      const reply =
        items.length === 1
          ? await workstationRequest('qserver-addQueueItem', { item: items[0], pos: 'back' })
          : await (await request('queue-samples', undefined, 'POST', { items })).json();
      setNotice(
        reply.success
          ? `Queued ${items.map((i) => i.name).join(', ')}.`
          : reply.msg || 'Request rejected.',
      );
    } catch (e) {
      setNotice(`${e.message} Check the queue before repeating.`);
    } finally {
      setBusy(false);
    }
  }
  function queueScans() {
    if (problem) return;
    const items = drafts.flatMap((d, i) =>
      selected[i]
        ? [
            {
              name: 'load_sample',
              item_type: 'plan',
              args: [selected[i].holder_id, selected[i].id, selected[i].updated, state.bookmark_goto_max_um],
            },
            d.item,
          ]
        : [d.item],
    );
    enqueue(items);
  }
  // Shift+click saves the spot under the pointer: for the next listed sample, or as a new one.
  function saveSpot(p, at) {
    cancelMove();
    if (!state?.bookmarks_enabled) {
      setNotice('Start Finch with --bookmarks to save samples.');
      return;
    }
    setNotice('');
    const position = request('click-position?' + new URLSearchParams({ x: p.x, y: p.y, width: p.width, height: p.height })).then((r) => r.json());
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
    setAdding({ id, at, position, pixel: [p.x, p.y] });
    position.then((pose) => setAdding((now) => (now?.id === id ? { ...now, pose } : now)), () => {});
  }
  async function addSample(spec, position) {
    const pose = await position;
    await bookmarks.edit({ op: 'add', ...spec, pose });
  }
  async function imageClick(e) {
    const img = e.currentTarget,
      r = img.getBoundingClientRect();
    if (
      !img.naturalWidth ||
      !r.width ||
      !r.height ||
      busy ||
      (e.detail > 1 && mode !== 'Move' && !e.shiftKey && !e.ctrlKey)
    )
      return;
    const p = {
      width: img.naturalWidth,
      height: img.naturalHeight,
      scale: r.width / img.naturalWidth,
      x: ((e.clientX - r.left) * img.naturalWidth) / r.width,
      y: ((e.clientY - r.top) * img.naturalHeight) / r.height,
    };
    if ((e.shiftKey || e.ctrlKey) && mode !== PLACE) {
      saveSpot(p, { x: e.clientX, y: e.clientY });
      return;
    }
    if (mode === 'Sample points') return;
    img.focus({ preventScroll: true });
    if (mode === PLACE) {
      const mark = scope?.overlays?.filter(m => m.shown);
      if (mark?.length !== 1) setNotice('Choose one beam mark first.');
      else if (window.confirm(`Move the beam mark “${mark[0].name}” here? This changes it for everyone.`)) placeMark([p.x, p.y]);
    } else if (mode === 'Move') {
      if (point?.move_id && sameSpot(point, p) && confirmMove) confirmMove();
      else preview(p);
    } else {
      setBusy(true);
      setPlaced(null);
      setMarked([]);
      try {
        const response = await request(
          'scan-center?' + new URLSearchParams({ ...p, stack: 'piezo' }),
        );
        setPlaced((await response.json()).xy);
      } catch (err) {
        setNotice(err.message);
      } finally {
        setBusy(false);
      }
    }
  }
  const beam = scope?.center;
  return (
    <div
      className="microscope"
      onKeyDown={(e) => {
        if (e.key === 'Escape') cancelMove();
      }}
    >
      <div className="microscope-strip">
        <strong className={`queue-badge ${color}`}>Queue: {label}</strong>
        <strong>
          Attenuation (1/T):{' '}
          {Number.isFinite(scope?.attenuation)
            ? `${Number(scope.attenuation.toPrecision(4))}×`
            : 'Unknown'}
        </strong>
        <label className="image-tool">
          Image tool{' '}
          <select
            value={mode}
            disabled={busy}
            onChange={(e) => {
              cancelMove();
              setMode(e.target.value);
              setNotice('');
            }}
          >
            {['Move', PLACE, 'Sample points', 'Line X', 'Line Y', 'Grid'].map((t) => (
              <option key={t}>{t}</option>
            ))}
          </select>
        </label>
      </div>
      {state?.bookmarks_enabled && <PlacingBar placing={placing} off={mode === PLACE} holder={onStage?.name} />}
      {mode === 'Move' && <MoveBar point={point} vertical="Y" ready={Boolean(confirmMove)} move={confirmMove} cancel={cancelMove} problem={point?.move_note} hint="Click a spot in the picture to bring it into the beam." />}
      <div className="microscope-layout">
        <div>
          {url ? (
            <ZoomView camera="on-axis" size={[w, h]} moving={shown.moving}>
              <img
                className="camera"
                src={url}
                 alt="Latest on-axis camera frame"
                 title={mode === 'Move' ? [previewHint, confirmMove && 'Click again to move; Esc cancels.'].filter(Boolean).join(' · ') : undefined}
                tabIndex={0}
                draggable={false}
                onClick={imageClick}
                onMouseDown={(e) => e.shiftKey && e.preventDefault()}
                onLoad={(e) => {
                  const { naturalWidth: w, naturalHeight: h } = e.currentTarget;
                  setDims((prev) => (prev?.[0] === w && prev?.[1] === h ? prev : [w, h]));
                  setShown((prev) => ({ pose: framePose, moving: stageMoved(prev.pose, framePose) }));
                }}
              />
              <svg aria-label="Beam, sample and scan overlays" viewBox={`0 0 ${w} ${h}`}>
                {beam && (
                  <g className="beam-mark">
                    <path d={`M ${beam[0] - 12} ${beam[1]} h24 M ${beam[0]} ${beam[1] - 12} v24`} />
                    {scope.beam_size?.every((v) => v > 0) && (
                      <ellipse
                        cx={beam[0]}
                        cy={beam[1]}
                        rx={scope.beam_size[0] / 2}
                        ry={scope.beam_size[1] / 2}
                      />
                    )}
                  </g>
                )}
                {aligned && <SampleMarks samples={records} scope={scope} size={[w, h]} target={placing.target?.id} mounted={mounted}
                  chosen={[bookmarks.selected?.id, ...marked.map((m) => m.id)]} draft={adding} />}
                {aligned && drafts.map((d, i) => <ScanOverlay key={i} scope={scope} draft={d} />)}
                {mode === 'Move' && point && point.width === w && point.height === h && (
                  <MoveMark point={point} size={[w, h]} ready={Boolean(confirmMove)} />
                )}
              </svg>
            </ZoomView>
          ) : (
            <p>{error || 'Waiting for a frame…'}</p>
          )}
        </div>
      </div>
      {adding && <AddSample key={adding.id} at={adding.at} position={adding.position} holders={holders} mounted={mounted}
        holder={mounted} typed={typed} save={addSample} close={() => setAdding(null)} />}
      {hidden && <small role="status">{hidden}</small>}
      {strayed > 0 && <small role="status">The Huber moved since {strayed === 1 ? 'one sample was' : `${strayed} samples were`} saved. Marks
        allow for it, but going to a sample moves only the piezo.</small>}
      <small className="camera-readbacks">
        Piezo XY ({scope?.units || '—'}):{' '}
        {['piezo_x', 'piezo_y'].map((k) => scope?.pose[k]?.toFixed(2) ?? '—').join(', ')} · Z:{' '}
        {scope?.pose.piezo_z?.toFixed(2) ?? '—'} · Huber XY (mm):{' '}
        {['stage_x', 'stage_y'].map((k) => scope?.pose[k]?.toFixed(3) ?? '—').join(', ')}
        {scope?.timestamp && <> · Read at {new Date(scope.timestamp * 1000).toLocaleTimeString()}</>} {scopeError}
        {' '}{motionStatus}
      </small>
      {scanning && (
        <fieldset>
          <legend>
            {mode === 'Sample points'
              ? 'One count per marked sample'
              : `${mode} scan · absolute piezo XY`}
          </legend>
          <p>
            {mode === 'Sample points'
              ? 'Mark samples in Bookmarks for a bounded XYZ recall and count at each position.'
              : 'Click a center on the image, or mark samples in Bookmarks for a bounded recall before each scan.'}
            {' '}{marked.length} marked.
          </p>
          {mode !== 'Sample points' && (
            <>
              <button
                disabled={
                  !aligned || ![scope?.pose.piezo_x, scope?.pose.piezo_y].every(Number.isFinite)
                }
                onClick={() => {
                  setPlaced([scope.pose.piezo_x, scope.pose.piezo_y]);
                  setMarked([]);
                }}
              >
                Center on current XY
              </button>
              <label>
                Span {mode === 'Line Y' ? 'Y' : 'X'} (µm)
                <input
                  type="number"
                  min="0"
                  value={width}
                  onChange={(e) => setWidth(e.target.value)}
                />
              </label>
              <label>
                Points {mode === 'Line Y' ? 'Y' : 'X'}
                <input type="number" min="2" value={nx} onChange={(e) => setNx(e.target.value)} />
              </label>
              {mode === 'Grid' && (
                <>
                  <label>
                    Span Y (µm)
                    <input
                      type="number"
                      value={height}
                      onChange={(e) => setHeight(e.target.value)}
                    />
                  </label>
                  <label>
                    Points Y
                    <input
                      type="number"
                      min="2"
                      value={ny}
                      onChange={(e) => setNy(e.target.value)}
                    />
                  </label>
                </>
              )}
            </>
          )}
          <label>
            Detector names (comma-separated)
            <input value={detectors} onChange={(e) => setDetectors(e.target.value)} />
          </label>
          {problem && <small>{problem}</small>}
          <button
            disabled={busy || !state?.connected || !!problem || !drafts.length}
            onClick={queueScans}
          >
            Queue{' '}
            {mode === 'Sample points'
              ? 'sample counts'
              : mode === 'Grid'
                ? 'grid scan'
                : 'line scan'}{' '}
            · {drafts.reduce((n, d) => n + d.n, 0)} points
          </button>
        </fieldset>
      )}
      <output role="status">{notice}</output>
    </div>
  );
}
