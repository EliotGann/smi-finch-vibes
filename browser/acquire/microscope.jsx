import React, { useState } from 'react';
import ZoomView from './ZoomView';
import PlacingBar from './PlacingBar';
import SampleMarks from './SampleMarks';
import MoveMark, { MoveBar, sameSpot } from './MoveMark';
import { hasPosition, huberMoved, poseOf } from './sampleData';
import { footprint, project } from './scanGeometry';
import { ImageTool } from './spots';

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

export function Microscope({ bare, bookmarks, state, scope: status, framePose, scopeError, url, error, point, previewHint, motionStatus,
  preview, confirmMove, cancelMove, placing, spots, tool, setTool, scan, scanCenters, pickCenter, find }) {
  const [shown, setShown] = useState({ pose: null, moving: false }), [dims, setDims] = useState(null);
  // Everything drawn over the image uses the stage position that image was taken at.
  const scope = status && { ...status, pose: { ...status.pose, ...shown.pose } };
  const { samples = [], holders = [], marked, mounted } = bookmarks;
  const records = [...samples.filter(s => s.holder_id === mounted || s.holder_id === bookmarks.selected?.holder_id || marked.some(m => m.id === s.id)), ...(find?.planned || [])];
  const onStage = holders.find((h) => h.id === mounted);
  const aligned = url && dims && scope?.size?.every((v, i) => v === dims[i]) && ['um', 'µm', 'μm'].includes(scope.units);
  const [w, h] = dims || [1, 1];
  const saved = records.filter(hasPosition);
  const hidden = saved.length > 0 && dims && scope && (!aligned || !project(scope, [0, 0]))
    ? !scope.center ? 'Choose one beam mark to see the samples on the image.'
      : 'Samples are not shown: the image, its calibration or a stage readback is missing.' : '';
  function imageClick(e) {
    const img = e.currentTarget, r = img.getBoundingClientRect();
    if (!img.naturalWidth || !r.width || !r.height) return;
    const p = {
      width: img.naturalWidth,
      height: img.naturalHeight,
      scale: r.width / img.naturalWidth,
      x: ((e.clientX - r.left) * img.naturalWidth) / r.width,
      y: ((e.clientY - r.top) * img.naturalHeight) / r.height,
    };
    if (!bare && (e.shiftKey || e.ctrlKey || tool === 'add')) {
      if (e.detail < 2) spots.save(p, { x: e.clientX, y: e.clientY }, 'on-axis');
      return;
    }
    img.focus({ preventScroll: true });
    if (tool === 'bar') {
      if (e.detail < 2) find.listening ? find.click(p, 'on-axis') : find.set({ notice: find.hint });
    } else if (tool === 'scan') pickCenter(p);
    else if (point?.move_id && sameSpot(point, p) && confirmMove) confirmMove();
    else preview(p);
  }
  const beam = scope?.center;
  const here = scope && [scope.pose.piezo_x, scope.pose.piezo_y];
  const plans = aligned ? scanCenters(here).map((c) => footprint(scan, c)).filter(Boolean) : [];
  return (
    <div className="microscope" onKeyDown={(e) => { if (e.key === 'Escape') cancelMove(); }}>
      {!bare && <div className="microscope-strip">
        <ImageTool tool={tool} setTool={(t) => { cancelMove(); setTool(t); }} picking={scan.where === 'spot'} bar={find?.open} />
      </div>}
      {!bare && tool === 'add' && state?.bookmarks_enabled && <PlacingBar placing={placing} holder={onStage?.name} direct />}
      {tool !== 'add' && <MoveBar point={tool === 'move' ? point : null} vertical="Y" ready={Boolean(confirmMove)} move={confirmMove} cancel={cancelMove} problem={tool === 'move' && point?.move_note}
        hint={state?.exchanging ? `Moves wait: ${state.idle_blocker}` : tool === 'bar' ? find.hint : tool === 'scan' ? 'Click the centre of the scan.' : `Click a spot in the picture to bring it into the beam.${bare ? '' : ` Shift+click ${placing.target ? `places ${placing.target.name}` : 'saves a sample there'}.`}`} />}
      <div className="microscope-layout">
        <div>
          {url ? (
            <ZoomView camera="on-axis" size={[w, h]} moving={shown.moving}>
              <img
                className="camera"
                src={url}
                alt="Latest on-axis camera frame"
                title={tool === 'move' ? [previewHint, confirmMove && 'Click again to move; Esc cancels.'].filter(Boolean).join(' · ') : undefined}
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
                {aligned && <SampleMarks samples={records} at={(p) => project(scope, [p.piezo_x, p.piezo_y], [p.stage_x, p.stage_y])} now={scope.pose} axis="z"
                  size={[w, h]} target={placing.target?.id} mounted={mounted} chosen={[bookmarks.selected?.id, ...marked.map((m) => m.id)]}
                  draft={spots.adding && (spots.adding.camera === 'on-axis' || spots.adding.pose) ? spots.adding : null} />}
                {plans.map((d, i) => <ScanOverlay key={i} scope={scope} draft={d} />)}
                {tool === 'move' && point && point.width === w && point.height === h && (
                  <MoveMark point={point} size={[w, h]} ready={Boolean(confirmMove)} />
                )}
              </svg>
            </ZoomView>
          ) : (
            <p>{error || 'Waiting for a frame…'}</p>
          )}
        </div>
      </div>
      {hidden && <small role="status">{hidden}</small>}
      <small className="camera-readbacks">
        Fine stage XY ({scope?.units || '—'}):{' '}
        {['piezo_x', 'piezo_y'].map((k) => scope?.pose[k]?.toFixed(2) ?? '—').join(', ')} · Z:{' '}
        {scope?.pose.piezo_z?.toFixed(2) ?? '—'} · Coarse stage XY (mm):{' '}
        {['stage_x', 'stage_y'].map((k) => scope?.pose[k]?.toFixed(3) ?? '—').join(', ')}
        {scope?.timestamp && <> · Read at {new Date(scope.timestamp * 1000).toLocaleTimeString()}</>} {scopeError}
        {' '}{motionStatus}
      </small>
      {saved.length > 0 && <small>An arrow at a sample: it is above or below the present Z. Choose a sample to see how far.</small>}
    </div>
  );
}
