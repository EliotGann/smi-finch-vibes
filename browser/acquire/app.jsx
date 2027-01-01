import React, { useEffect, useRef, useState } from 'react';
import { usePassing } from './usePassing';
import { createPortal } from 'react-dom';
import Alignment from './Alignment';
import BeamSetup from './BeamSetup';
import Exchanger from './Exchanger';
import { HomingAsk, HomingReminder, StageNote, StageCheck } from './Homing';
import { CheckPositions } from './BarTools';
import { TurnBar } from './BarMany';
import { MorningNote } from './GoingHome';
import FindBar from './FindBar';
import Go from './Go';
import Next from './Next';
import Problems from './Problems';
import Bookmarks, { recallBlocker, HolderOptions, putOnStage } from './Bookmarks';
import { useBookmarks } from './useBookmarks';
import { useFindBar } from './useFindBar';
import { usePhoto } from './usePhoto';
import { Experiment } from './experiment';
import BeamMarks from './BeamMarks';
import Lighting from './Lighting';
import QuickScan, { asNumbers, FIRST as QUICK } from './QuickScan';
import SampleMarks from './SampleMarks';
import PlacingBar from './PlacingBar';
import { projectTop } from './scanGeometry';
import { hasPosition, poseOf, fatesOf } from './sampleData';
import { ImageTool, useSpots } from './spots';
import { Environment, Shutter } from './panels';
import ZoomView from './ZoomView';
import { Microscope, stageMoved } from './microscope';
import MoveMark, { MoveBar, sameSpot } from './MoveMark';
import Samples from './Samples';
import { usePlacing } from './usePlacing';
import { useFillBar } from './useFillBar';
import { useBack } from './useBack';
import BackTo from './BackTo';
import { AxisTargets, BeamlineTargets } from './Positions';
import { onRequest } from '../windows';
import Guard from '../Guard';
import Help from '../help/Help';
import { HelpLink } from '../help/topic';

const DOES = { mv: 'Move', mvr: 'Move', move_stages: 'Move', move_piezo_xy: 'Move', move_piezo_xz: 'Move', move_huber_xy: 'Move', move_huber_xz: 'Move', load_sample: 'Going to the sample', count: 'Measurement',
  scan: 'Scan', rel_scan: 'Scan', grid_scan: 'Scan', rel_grid_scan: 'Scan', camera_snapshot: 'Camera pictures', det_exposure_time: 'Exposure', move_slit: 'Move' };
// What happened to the last immediate command, without the names of plans and states.
export function commandWords({ plan, device, state, outcome, message }) {
  const what = /acquire_time$/.test(device || '') ? 'Brightness' : DOES[plan] || String(plan).replaceAll('_', ' ');
  if (['accepted', 'sending'].includes(state)) return `${what}…`;
  if (state === 'finished' && outcome === 'completed') return `${what}: done.`;
  return `${what} did not work: ${message || outcome || state}`;
}

const HELP_FOR = {
  Samples: { id: 'place-samples', title: 'How to place samples on a bar' },
  Experiment: { id: 'measure-all', title: 'How to measure all the samples' },
};
import { AXIS_HELP } from './words';
import { pictureError } from './cameraWords';

export async function request(path, signal, method = 'GET', body) {
  const response = await fetch(`/api/acquire/${path}`, {
    method,
    signal,
    cache: 'no-store',
    body: body && JSON.stringify(body),
    headers: {
      Authorization: `Bearer ${sessionStorage.getItem('smi.local') || ''}`,
      'Content-Type': 'application/json',
    },
  });
  if (!response.ok)
    throw Error((await response.json()).detail || `Unavailable (${response.status})`);
  return response;
}

// Await each request before scheduling another. Tabs that unmount release their subscription.
// An image may come with the stage position it was taken at; the period can depend on it.
export function usePoll(path, period, image = false) {
  const [value, setValue] = useState(null),
    [error, setError] = useState(''),
    [pose, setPose] = useState(null);
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    const wait = typeof period === 'function' ? period : () => period;
    let timer,
      url,
      failures = 0,
      last = null,
      delay = wait();
    async function tick() {
      try {
        const r = await request(path, controller.signal);
        const result = image ? await r.blob() : await r.json();
        if (controller.signal.aborted) return;
        if (url) URL.revokeObjectURL(url);
        setValue(image ? (url = URL.createObjectURL(result)) : result);
        setError('');
        failures = 0;
        const now = JSON.parse(r.headers.get('X-Pose') || 'null');
        setPose(now);
        delay = wait(last, now);
        last = now;
      } catch (err) {
        if (!controller.signal.aborted) {
          failures += 1;
          if (!image || failures > 4) setValue(null); // a picture stays through a few missed frames: gone, it would take its zoom with it
          setError(err.message);
        }
        delay = Math.min(10000, delay * 2);
      }
      if (!controller.signal.aborted) timer = setTimeout(tick, delay);
    }
    tick();
    return () => {
      controller.abort();
      clearTimeout(timer);
      if (url) URL.revokeObjectURL(url);
    };
  }, [path, period, image]);
  return [value, error, pose];
}

const framePace = (before, now) => (stageMoved(before, now) ? 60 : 250);

function AxisPad({ stack, jogs, allowed, send }) {
  const [entries, setEntries] = useState({});
  const visible = (jogs || []).filter(({ device }) =>
    stack === 'huber' ? device.startsWith('stage_') : !device.startsWith('stage_'),
  );
  const axisName = (device) => device.replace(/^(sample_piezo_|stage_)/, '');
  const order = ['z', 'x', 'y', 'th', 'theta', 'chi'];
  visible.sort((a, b) => order.indexOf(axisName(a.device)) - order.indexOf(axisName(b.device)));
  return (
    <aside className="axis-pad" aria-label={`${stack} jog controls`}>
      <strong title={stack === 'huber' ? 'The big stage: moves in millimetres' : 'The small, precise stage: moves in micrometres'}>{stack === 'huber' ? 'Coarse stage (Huber)' : 'Fine stage (piezo)'}</strong>
      {!visible.length && <small>No jog controls available</small>}
      {visible.map(({ device, step, units, maximum }) => {
        const axis = axisName(device);
        const text = entries[device] ?? String(step);
        const amount = Number(text);
        const unit = { um: 'µm', deg: '°' }[units] || units;
        const valid = Number.isFinite(amount) && amount > 0 && amount <= (maximum ?? step);
        const blocked = !valid || !allowed('mvr', device);
        const jogButton = sign => (
          <button aria-label={`Jog ${device} ${sign > 0 ? '+' : '−'}${text} ${unit}`}
            disabled={blocked} onClick={() => send('jog', sign * amount, device)}>
            {axis === 'z' ? (sign > 0 ? '↑ Up' : '↓ Down') : (sign > 0 ? '+' : '−')}
          </button>
        );
        return <div className="axis-pair" key={device}>
          <strong title={AXIS_HELP[axis]}>{axis === 'z' ? 'Focus Z' : axis.toUpperCase()}</strong>
          {jogButton(-1)}
          <label className="jog-amount" title={`Step for ${device}, up to ${maximum ?? step} ${unit}`}>
            <input type="number" step="any" min="0" max={maximum ?? step} value={text}
              readOnly={maximum == null} aria-label={`${device} jog amount (${unit})`} aria-invalid={!valid}
              onChange={e => setEntries({ ...entries, [device]: e.target.value })} />
            {unit}
          </label>
          {jogButton(1)}
        </div>;
      })}
    </aside>
  );
}

function TopView({ url, marks = [], point, click, hint, ready, children }) {
  const [size, setSize] = useState([1, 1]);
  return <ZoomView camera="top" size={size}>
    <img className="camera" src={url} alt="Latest top-down camera frame" draggable={false} title={hint}
      onMouseDown={e => e.shiftKey && e.preventDefault()}
      onClick={e => {
        const r = e.currentTarget.getBoundingClientRect(), { naturalWidth: width, naturalHeight: height } = e.currentTarget;
        if (width) click(e, { width, height, scale: r.width / width, x: ((e.clientX - r.left) * width) / r.width, y: ((e.clientY - r.top) * height) / r.height });
      }}
      onLoad={e => {
        const { naturalWidth: w, naturalHeight: h } = e.currentTarget;
        setSize(old => (old[0] === w && old[1] === h ? old : [w, h]));
      }} />
    <svg aria-label="Beam path and beam centre" viewBox={`0 0 ${size.join(' ')}`}>
      {marks.map(({ n, center: [x, y], size: [w, h] }) => <g key={n} className={n === 1 ? 'beam-path' : 'beam-mark'}>
        <rect x={x - w / 2} y={y - h / 2} width={w} height={h} />
        {n !== 1 && <path d={`M${x - 12} ${y}h24M${x} ${y - 12}v24`} />}
      </g>)}
      {children?.(size)}
      {point && <MoveMark point={point} size={size} ready={ready} />}
    </svg>
  </ZoomView>;
}

function TopTools({ staff, stack, scope, ready, picking, setPicking, step, setStep, stop }) {
  const record = scope?.calibrated?.[stack], calibration = scope?.calibration;
  const unit = stack === 'huber' ? 'mm' : 'µm';
  return <div className="top-tools">
    <small>{record ? `Moves X and Z. Calibrated for the ${stack} ${record.made}.`
      : `Look only: not calibrated for the ${stack} yet.`}</small>
    {staff && !calibration?.running && <>
      <label>Largest step ({unit}) <input type="number" min="0" step="any" value={step} onChange={e => setStep(e.target.value)} /></label>
      <button aria-pressed={picking} disabled={!ready || !(+step > 0)} onClick={() => setPicking(!picking)}>
        {picking ? 'Cancel: do not calibrate' : `Calibrate ${stack}`}</button>
      {picking && <strong role="status">Click a corner or distinct spot on the sample.</strong>}
    </>}
    {calibration?.running && <button onClick={stop}>Stop calibrating</button>}
    {calibration?.message && <span role="status">{calibration.message}</span>}
  </div>;
}

// The Beam setup page shows this camera too, without what belongs to samples and quick scans.
const NO_BOOKMARKS = { samples: [], holders: [], marked: [], mounted: null, selected: null, select() {}, setMarked() {} };

let lastFind = 0; // the last asking to find the bar that was answered, so that coming back to the page does not ask again

export function Camera({ state, bookmarks, staff, placing, wish, setup }) {
  if (setup) {
    bookmarks = NO_BOOKMARKS;
    placing = {};
  }
  const [topLarge, setTopLarge] = useState(false);
  const [topUrl, topError] = usePoll('top-frame', topLarge ? 300 : 1000, true);
  const [topScope] = usePoll('top-status', topLarge ? 1500 : 5000);
  const [picking, setPicking] = useState(false), [step, setStep] = useState(setup ? '1' : '1000');
  const [beamline] = usePoll('beamline-status', 2000);
  const [markNotice, setMarkNotice] = useState('');
  const [url, error, framePose] = usePoll('frame', framePace, true);
  const [scope, scopeError] = usePoll('microscope-status', 2000);
  const [message, setMessage] = useState(''),
    [pending, setPending] = useState(false);
  const [previewStack, setPreviewStack] = useState(setup ? 'huber' : 'piezo'),
    [previewText, setPreviewText] = useState('');
  const [previewBusy, setPreviewBusy] = useState(false);
  const [review, setReview] = useState(null);
  const [point, setPoint] = useState(null);
  const [receipt, setReceipt] = useState(null);
  const [tool, setTool] = useState(wish?.what === 'place' ? 'add' : 'move'), [scan, setScan] = useState(QUICK), [spot, setSpot] = useState(null), [quickNotice, setQuickNotice] = usePassing();
  useEffect(() => { if (wish?.what === 'place') setTool('add'); }, [wish]);
  useEffect(() => { if (wish?.what === 'find' && !setup && wish.at !== lastFind) { lastFind = wish.at; find.start(); } }, [wish]); // eslint-disable-line react-hooks/exhaustive-deps
  const spots = useSpots({ request, state, bookmarks, placing, cancelMove: () => cancelPreview() });
  const previewVersion = useRef(0);
  const asked = useRef(null), again = useRef(false); // a second click may come before the answer to the first
  function cancelPreview() {
    previewVersion.current++;
    setReview(null);
    setPoint(null);
    setPreviewText('');
  }
  useEffect(() => {
    if (!review) return;
    const timer = setTimeout(() => {
      setPoint(null);
      setReview(null);
      setPreviewText('Preview expired. Click again to review a fresh move.');
    }, 30000);
    return () => clearTimeout(timer);
  }, [review]);
  const live = state?.mode === 'live monitor';
  async function preview(spot) {
    if (!live || pending) return;
    if (previewBusy) {
      again.current ||= sameSpot(asked.current, spot);
      return;
    }
    const { x, y, width, height } = spot;
    cancelPreview();
    asked.current = spot;
    again.current = false;
    const version = previewVersion.current;
    setPreviewBusy(true);
    try {
      const p = await (
        await request(
          'click-preview?' + new URLSearchParams({ stack: previewStack, x, y, width, height, camera: topLarge ? 'top' : 'on-axis' }),
        )
      ).json();
      if (version !== previewVersion.current) return;
      setPoint({ ...p, width, height });
      setPreviewText(
        `${p.stack} at pixel (${p.x.toFixed(1)}, ${p.y.toFixed(1)}), beam (${p.center.join(', ')}), χ ${p.chi.toFixed(3)}°: Δx ${p.dx.toFixed(4)}, Δ${topLarge ? 'z' : 'y'} ${p.dy.toFixed(4)} ${p.units}${p.move_note ? ' · ' + p.move_note : ''}`,
      );
      if (p.move_id && again.current && canMove) await moveXY(p);
      else if (p.move_id) setReview(p);
    } catch (err) {
      if (version === previewVersion.current) setPreviewText(err.message);
    } finally {
      setPreviewBusy(false);
    }
  }
  const caps = state?.capabilities;
  async function goTo(pose) {
    setPending(true);
    try {
      setReceipt(await (await request('go-back', undefined, 'POST', { pose })).json());
      setMessage('');
    } finally {
      setPending(false);
    }
  }
  // The HTTP acknowledgement can arrive before the next status poll. Keep the
  // control busy until the monitor has observed that command (or a newer one).
  const command =
    receipt && (!state?.command || receipt.sent_at > state.command.sent_at)
      ? receipt
      : state?.command;
  const ready =
    state?.connected &&
    state?.idle &&
    !pending &&
    !['sending', 'accepted', 'unknown'].includes(command?.state);
  const allowed = (plan, device) =>
    ready && caps?.plans.includes(plan) && caps.movable.includes(device);
  const find = useFindBar({ request, bookmarks, state, scope, ready, goTo, accept: bookmarks.accept });
  const findBlocker = !ready ? state?.idle_blocker || 'Waiting for the stage and the queue.' : !caps?.plans.includes('move_stages') ? 'The worker does not offer move_stages.' : '';
  useEffect(() => { setTool((was) => (find.open ? 'bar' : was === 'bar' ? 'move' : was)); }, [find.open]);
  const canMove = ready && Boolean(caps?.plans.includes(`move_${previewStack}_${topLarge ? 'xz' : 'xy'}`));
  async function moveXY(review) {
    if (!review || !canMove || !(topLarge ? topUrl : url)) return;
    cancelPreview();
    setPending(true);
    try {
      const cmd = await (
        await request('click-move', undefined, 'POST', { move_id: review.move_id, camera: topLarge ? 'top' : 'on-axis' })
      ).json();
      setReceipt(cmd);
      setMessage('');
    } catch (err) {
      setMessage(err.message);
    } finally {
      setPending(false);
    }
  }
  async function calibrate(body) {
    setPicking(false);
    try {
      await request('calibrate', undefined, 'POST', body);
      setMessage('');
    } catch (err) {
      setMessage(err.message);
    }
  }
  function changeScan(change) {
    setScan(now => ({ ...now, ...change }));
    setQuickNotice('');
    // The next click in the picture is the centre as soon as that is what is asked for.
    if ('where' in change) {
      setSpot(null);
      setTool(change.where === 'spot' ? 'scan' : tool === 'scan' ? 'move' : tool);
      if (change.where === 'spot') setTopLarge(false);
    }
  }
  async function pickCenter(p) {
    try {
      setSpot((await (await request('scan-center?' + new URLSearchParams({ x: p.x, y: p.y, width: p.width, height: p.height, stack: 'piezo' }))).json()).xy);
      setQuickNotice('');
    } catch (err) {
      setQuickNotice(err.message);
    }
  }
  async function runQuick(body) {
    setQuickNotice(body.now ? '' : 'Adding…');
    try {
      let reply = await (await request('quick-scan', undefined, 'POST', body)).json();
      if (reply.ask) {
        if (!window.confirm(`${reply.ask.join('.\n\n')}.\n\nMeasure anyway?`)) return setQuickNotice('Nothing was added.');
        reply = await (await request('quick-scan', undefined, 'POST', { ...body, confirmed: true })).json();
      }
      if (body.now) setReceipt(reply);
      else setQuickNotice(reply.message);
    } catch (err) {
      setQuickNotice(err.message);
    }
  }
  const onStage = (bookmarks.samples || []).filter(s => s.holder_id === bookmarks.mounted);
  const scanCenters = here => (scan.where === 'here' ? [here] : scan.where === 'spot' ? [spot]
    : onStage.filter(s => hasPosition(s) && bookmarks.marked.some(m => m.id === s.id)).map(s => [poseOf(s).piezo_x, poseOf(s).piezo_y]));
  const now = { ...scope?.pose, ...framePose }, topBeam = topScope?.overlays?.find(m => m.n === 4)?.center;
  const topAt = pose => projectTop(topScope, topBeam, now, pose);
  const topBlind = !topScope?.calibrated?.piezo ? 'Samples show here once staff calibrated this camera for the fine stage (piezo).'
    : topBeam && Number.isFinite(now.piezo_x) && !topAt({ piezo_x: 0, piezo_z: 0 }) ? 'Samples are not shown: the Huber turned (phi) since this camera was calibrated.' : '';
  function topClick(e, p) {
    if (tool === 'bar') {
      if (e.detail < 2) find.click(p, 'top');
    } else if (!picking && (e.shiftKey || e.ctrlKey || tool === 'add')) {
      if (e.detail < 2) spots.save(p, { x: e.clientX, y: e.clientY }, 'top');
    } else if (picking) {
      const unit = previewStack === 'huber' ? 'mm' : 'µm';
      if (window.confirm(`Calibrate here? The ${previewStack} moves X and Z by up to ±${step} ${unit}, then returns. Check that nothing is in the way.`))
        calibrate({ ...p, stack: previewStack, step: +step });
      else setPicking(false);
    } else if (review && sameSpot(point, p)) moveXY(review);
    else preview(p);
  }
  const exposureBlocker = device =>
    !state?.connected ? 'Waiting for the queue connection'
      : !caps ? 'Allowed plans and devices unavailable'
        : !device ? 'No exposure device set'
          : !caps.plans.includes('mv') || !caps.movable.includes(device) ? 'The worker does not offer this camera’s exposure yet'
            : pending ? 'Sending request'
              : !state.idle ? state.idle_blocker || 'Worker not ready'
                : !ready ? `Previous command: ${command.state}; check history` : '';
  async function changeMark(body) {
    cancelPreview();
    setMarkNotice('Changing…');
    try {
      const reply = await request('overlay', undefined, 'POST', { camera: topLarge ? 'top' : 'on-axis', ...body });
      setMarkNotice((await reply.json()).message);
    } catch (err) {
      setMarkNotice(err.message);
    }
  }
  const send = (action, value, device) => post(action, { value, device });
  const back = useBack(now, state?.connected && state?.idle, async pose => {
    setPending(true);
    try {
      setReceipt(await (await request('go-back', undefined, 'POST', { pose })).json());
      setMessage('');
      return true;
    } catch (err) {
      setMessage(err.message);
      return false;
    } finally {
      setPending(false);
    }
  });
  async function post(action, body) {
    setPending(true);
    try {
      const cmd = await (await request(action, undefined, 'POST', body)).json();
      setReceipt(cmd);
      setMessage('');
    } catch (err) {
      setMessage(err.message);
    } finally {
      setPending(false);
    }
  }
  const handles = <>
    <BeamMarks key={topLarge ? 'top' : 'on-axis'} top={topLarge} marks={(topLarge ? topScope : scope)?.overlays} change={changeMark} notice={markNotice} staff={staff} />
    <AxisPad stack={previewStack} jogs={caps?.jogs} allowed={allowed} send={send} />
    <AxisTargets stack={previewStack} jogs={caps?.jogs} pose={scope?.pose} allowed={allowed} move={send} />
  </>;
  return (
    <section className={setup ? 'camera-setup' : undefined}>
      {state?.mode === 'simulation' && !setup && <p>Synthetic image</p>}
      <div className="camera-tools">
      {!setup && <Shutter status={beamline} state={state} staff={staff} post={async (path, body) => {
        try {
          await request(path, undefined, 'POST', body);
          setMessage('');
          return '';
        } catch (err) {
          if (path !== 'direct-beam') setMessage(err.message);
          return err.message;
        }
      }} />}
        {state?.bookmarks_enabled && (bookmarks.holders || []).length > 1 && <label title="The bar or holder that carries the samples now in the beam">On the stage{' '}
          <select aria-label="Bar on the stage" value={bookmarks.mounted || ''} onChange={(e) => putOnStage(bookmarks, bookmarks.holders.find((h) => h.id === e.target.value)).catch((err) => setMessage(err.message))}>
            {!bookmarks.mounted && <option value="">None recorded</option>}<HolderOptions holders={bookmarks.holders} proposal={bookmarks.proposal} /></select></label>}
        {live && (
          <label>
             <span title="Which stage a click, a jog or a calibration moves">Stage</span>{' '}
            <select
              value={previewStack}
              disabled={previewBusy}
              onChange={(e) => {
                setPreviewStack(e.target.value);
                setPicking(false);
                setStep(e.target.value === 'huber' ? '1' : '1000');
                cancelPreview();
              }}
            >
              <option value="piezo">Fine stage (piezo)</option>
               <option value="huber">Coarse stage (Huber)</option>
            </select>
          </label>
        )}
      </div>
      {!setup && spots.form}
      {!setup && spots.notice && <p role="alert">{spots.notice}</p>}
      <div className={setup ? 'camera-page setup' : 'camera-page'}>
      <div className="camera-main">
      {topLarge && !setup && <ImageTool tool={tool === 'scan' ? 'move' : tool} setTool={t => { cancelPreview(); setTool(t); }} bar={find.open} />}
      {topLarge && tool === 'add' && state?.bookmarks_enabled && <PlacingBar placing={placing} holder={bookmarks.holders?.find(h => h.id === bookmarks.mounted)?.name} direct={tool === 'add'} />}
      {topLarge && tool !== 'add' && topScope?.calibrated?.[previewStack] && <MoveBar point={point} vertical="Z" ready={Boolean(review && canMove)} move={() => moveXY(review)} cancel={cancelPreview}
        problem={point?.move_note} hint={state?.exchanging ? `Moves wait: ${state.idle_blocker}` : 'Click a spot in the picture to bring it into the beam.'} />}
      {topLarge && (topUrl ? <TopView url={topUrl} marks={topScope?.overlays} point={point}
          click={topClick} hint={previewText} ready={Boolean(review && canMove)}>
          {size => <SampleMarks samples={onStage} at={topAt} now={now} axis="y" size={size} target={placing.target?.id} mounted={bookmarks.mounted}
            chosen={[bookmarks.selected?.id, ...bookmarks.marked.map(m => m.id)]} draft={spots.adding && (spots.adding.camera === 'top' || spots.adding.pose) ? spots.adding : null} />}
        </TopView>
        : <p>{pictureError(topError) || 'Waiting for a top-down frame…'}</p>)}
      {topLarge && <TopTools {...{ staff, ready, picking, setPicking, step, setStep }} stack={previewStack} scope={topScope}
        stop={() => calibrate({ stop: true })} />}
      {topLarge && (topBlind || onStage.some(hasPosition)) && <small>{topBlind || 'An arrow at a sample: it is above or below the present Y. A new sample gets the present Y.'}</small>}
      {topLarge && <small role="status">{message || previewText || (command && commandWords(command))}</small>}
      <div hidden={topLarge}>
      <Microscope
        bare={setup}
        bookmarks={bookmarks}
        {...{ state, scope, framePose, scopeError, url, error, point, preview, placing, spots, tool, setTool, scanCenters, pickCenter, find }}
        scan={asNumbers(scan)}
        cancelMove={cancelPreview}
        previewHint={previewText}
        motionStatus={<span role="status" title={command?.uid || undefined}>
          {message || (command && commandWords(command))}
          {state?.confirmation && ` · Exposure RBV: ${state.confirmation}`}
          {previewText && (!point || point.move_note) && ` · ${previewText}`}
          {review && caps && !caps.plans.includes(`move_${previewStack}_xy`) && ` · Preview only: worker lacks move_${previewStack}_xy`}
        </span>}
        confirmMove={
          canMove && !previewBusy && review ? () => moveXY(review) : null
        }
      />
      </div>
      <div className="camera-tools below">
      {topLarge
        ? <Lighting key="top" camera="Top-down" readback={topScope?.exposure} blocker={exposureBlocker(caps?.top_exposure)}
            send={value => send('top-exposure', value)} />
        : <Lighting key="on-axis" camera="On-axis" readback={state?.exposure_rbv} blocker={exposureBlocker(caps?.exposure)}
            send={value => send('exposure', value)} />}
      <BackTo back={back} blocked={!ready || !caps?.plans.includes('move_stages')} />
      </div>
      </div>
      <aside className="camera-side" aria-label="Second camera and positions">
        {!setup && <FindBar find={find} blocker={findBlocker} />}
        <button className="camera-inset" onClick={() => { cancelPreview(); setPicking(false); setTopLarge(!topLarge); }}
          aria-label={`Show the ${topLarge ? 'on-axis' : 'top-down'} camera large`}>
          {(topLarge ? url : topUrl)
            ? <img src={topLarge ? url : topUrl} alt={`${topLarge ? 'On-axis' : 'Top-down'} camera`} />
            : <span>{(topLarge ? error : pictureError(topError)) || 'Waiting for a frame…'}</span>}
          <span>{topLarge ? 'On-axis' : 'Top-down'} · click to enlarge</span>
        </button>
        {!setup && (
          <QuickScan scan={scan} set={changeScan} spot={spot} samples={onStage} marked={bookmarks.marked} setMarked={bookmarks.setMarked} caps={caps} ready={ready}
          connected={state?.connected} closed={beamline?.shutters?.photon === 'closed'} stray={beamline?.shutters?.fast === 'open' && !beamline.direct_beam && !beamline.scan} command={command} notice={quickNotice} run={runQuick}
          takeCameras={() => post('shot', { detectors: 'cameras' })} />
        )}
        {setup ? <details className="setup-more"><summary>Marks, jogs and positions</summary>{handles}</details> : <>{handles}<BeamlineTargets status={beamline} setpoints={caps?.setpoints} allowed={allowed} move={send} /></>}
      </aside>
      </div>
    </section>
  );
}

export function Capabilities({ caps }) {
  const [query, setQuery] = useState('');
  if (!caps) return <p>Allowed lists unavailable.</p>;
  const devices = caps.devices.filter((d) => d.toLowerCase().includes(query.toLowerCase()));
  return (
    <details>
      <summary>Capabilities for this workstation login</summary>
      <p>
        mv: {caps.plans.includes('mv') ? 'allowed' : 'missing'} · mvr:{' '}
        {caps.plans.includes('mvr') ? 'allowed' : 'missing'}
      </p>
      {[
        ['Exposure', caps.exposure],
        ...(caps.jogs?.length ? caps.jogs.map((j) => ['Jog', j.device]) : [['Jog', null]]),
      ].map(([label, device]) => (
        <p key={`${label}:${device}`}>
          {label}:{' '}
          {device
            ? `${device} (${caps.movable.includes(device) ? 'movable' : 'not listed as movable'})`
            : 'not bound'}
        </p>
      ))}
      <details>
        <summary>Allowed plans ({caps.plans.length})</summary>
        {caps.plans.join(', ')}
      </details>
      <label>
        Find a device{' '}
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="e.g. acquire_time"
        />
      </label>
      <p>{devices.length} matches (first 100)</p>
      <pre>{devices.slice(0, 100).join('\n')}</pre>
    </details>
  );
}

const queueButtons = [
  ['start', 'Start queue'],
  ['stop-after', 'Stop after current item'],
  ['cancel-stop', 'Cancel scheduled stop'],
  ['pause-deferred', 'Pause at checkpoint'],
  ['pause-immediate', 'Pause immediately'],
  ['resume', 'Resume plan'],
  ['stop-plan', 'Stop scan, keep data'],
  ['abort-plan', 'Abort scan, put back in queue'],
  ['reload', 'Reload profile and permissions'],
];

export function QueuePanel({ state, staff }) {
  const [busy, setBusy] = useState(false),
    [notice, setNotice] = useState('');
  async function issue(action) {
    if (
      !window.confirm(`${queueButtons.find(([id]) => id === action)[1]} on the shared QueueServer?`)
    )
      return;
    setBusy(true);
    setNotice('Sending request…');
    try {
      const expected = ['start', 'reload'].includes(action)
        ? state.queue_revision
        : state.running_uid;
      const response = await request('queue-action', undefined, 'POST', { action, expected });
      setNotice((await response.json()).message);
    } catch (err) {
      setNotice(err.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section>
      <h2>RunEngine controls</h2>
      <p>
        Running item:{' '}
        {state.running_uid ? `${state.running || 'Plan'} · ${state.running_uid}` : 'none'}
        {state.stop_pending && ' · Queue will stop after this item'}
        {state.pause_pending && ' · Pause requested'}
      </p>
      {state.queue_enabled ? (
        <>
          {queueButtons.filter(([action]) => staff || action !== 'reload').map(([action, label]) => (
            <button
              key={action}
              className={['stop-plan', 'abort-plan', 'reload'].includes(action) ? 'risky' : ''}
              disabled={busy || !!state.errors.queue || !state.queue_actions?.includes(action)}
              onClick={() => issue(action)}
            >
              {label}
            </button>
          ))}
          {staff && !state.queue_actions?.includes('reload') && <small>Reload needs an open, idle worker with queue autostart off.</small>}
          <output aria-live="polite">{notice}</output>
          {state.queue_message !== notice && <small>{state.queue_message}</small>}
        </>
      ) : (
        <p>
          Monitoring only. Launch with <code>--queue-controls</code> to enable these actions.
        </p>
      )}
    </section>
  );
}

export default function Acquire({ page, navigate, SidePanel, bookmarkSlot, staff, openRun }) {
  const [state, error] = usePoll('state', 1000);
  const catalog = useBookmarks(request);
  const [selectedId, select] = useState(null), [marked, setMarked] = useState(() => JSON.parse(sessionStorage.getItem('smi.marked') || '[]').map(id => ({ id })));
  useEffect(() => sessionStorage.setItem('smi.marked', JSON.stringify(marked.map(m => m.id))), [marked]);
  const selected = catalog.samples?.find(s => s.id === selectedId) || null;
  const [measuring, setMeasuring] = useState(0); // how often samples were sent here to be measured
  const [wish, setWish] = useState(null); // what the Camera page should open with
  const [adding, setAdding] = useState(false); // the Queue page opens on Add Item, not on the messages
  useEffect(() => { if (page !== 'QueueServer') setAdding(false); }, [page]);
  const [draftSample, setDraftSample] = useState(null), [receipt, setReceipt] = useState('');
  const queueFrame = useRef(null);
  function publishQueueState() {
    queueFrame.current?.contentWindow?.postMessage({ type: 'finch:queue-state', state, error, staff }, window.location.origin);
  }
  useEffect(publishQueueState, [state, error, staff]);
  useEffect(() => onRequest('control', 'show-sample', id => {
    const sample = catalog.samples?.find(s => s.id === id);
    if (sample) select(sample.id);
    setReceipt(sample ? `Selected ${sample.name} in the sample list.` : 'That sample is not in the present list.');
  }), [catalog.samples]);
  useEffect(() => {
    function openExperiment(event) {
      if (event.origin !== window.location.origin || event.source !== queueFrame.current?.contentWindow) return;
      if (event.data === 'finch:open-experiment') navigate('Experiment');
      if (event.data?.type === 'finch:open-run') openRun(event.data.uid);
    }
    window.addEventListener('message', openExperiment);
    return () => window.removeEventListener('message', openExperiment);
  }, [navigate, openRun]);
  const [helpStatus] = usePoll(page === 'Control help' ? 'beamline-status' : null, 10000);
  const waits = new Set([...(state?.queue || []), state?.running_item].flatMap((i) => [i?.sample_id, ...(i?.sample_ids || [])]).filter(Boolean));
  const queued = (catalog.samples || []).filter((s) => s.holder_id === catalog.mounted && waits.has(s.id)).length;
  const photo = usePhoto(request, catalog.mounted, state?.bookmarks_enabled);
  const bookmarks = { ...catalog, selected, select, marked, setMarked, queued, fates: fatesOf(state), photo };
  const fill = useFillBar({ request, samples: catalog.samples, mounted: catalog.mounted, enabled: state?.bookmarks_enabled, accept: catalog.accept, notify: setReceipt });
  const placing = { ...usePlacing(bookmarks), fill, edit: bookmarks.edit };
  const measure = (chosen) => { bookmarks.setMarked(chosen); setMeasuring((n) => n + 1); navigate('Experiment'); };
  const camera = (what) => { if (what === 'place') placing.resume(); setWish({ what, at: Date.now() }); navigate('Camera'); };
  return (
    <>
      {bookmarkSlot && createPortal(<SidePanel id="bookmark-panel" label="bookmarks" title="sample list" summary={<span>{selected?.name || 'On the stage'}</span>}>
        <div className="acquisition"><Bookmarks request={request} state={state} bookmarks={bookmarks} placing={placing} manage={() => navigate('Samples')}
          experiment={s => { setDraftSample({ ...s }); navigate('Experiment'); }}
          camera={() => navigate('Camera')} notify={setReceipt} /></div>
      </SidePanel>, bookmarkSlot)}
      <main>
        <div className="page-title">
          <h2>{{ Camera: 'Cameras and sample position', Samples: 'Samples and holders', Environment: 'Chamber and heating', QueueServer: 'Queue', 'Control help': 'Help' }[page] || page}{HELP_FOR[page] && <HelpLink {...HELP_FOR[page]} />}</h2>
          {state?.bookmarks_enabled && <MorningNote request={request} />}
          {state?.bookmarks_enabled && ['Camera', 'Alignment', 'Environment', 'Experiment', 'QueueServer'].includes(page) && <Next {...{ page, state, bookmarks, usePoll, navigate, measure }} camera={camera} />}
        </div>
        <HomingAsk />
        {['Camera', 'Samples'].includes(page) && <><StageNote /><StageCheck /><HomingReminder bookmarks={bookmarks} /></>}
        <Go item={state?.running_item} request={request} />
        {receipt && <p role="status">{receipt}</p>}
        {page === 'Camera' && state?.command?.plan === 'load_sample' && state.command.outcome !== 'completed' && !['sending', 'accepted'].includes(state.command.state) && <p role="status">
          {`The stage did not go to the sample: ${state.command.message || state.command.outcome || state.command.state}`}</p>}
        {(page === 'QueueServer' || page === 'Samples') && state?.bookmarks_enabled && <Problems bookmarks={bookmarks} state={state} request={request} why={placing.list.some(hasPosition) ? recallBlocker(state, placing.list.find(hasPosition), bookmarks.mounted) : 'No sample on the stage has a position.'}
          goto={async (s) => { select(s.id); navigate('Camera'); await request('bookmark', undefined, 'POST', { op: 'goto', holder_id: s.holder_id, sample_id: s.id, updated: s.updated }); }} />}
        {page === 'QueueServer' && <iframe ref={queueFrame} onLoad={publishQueueState} title="Live Finch QueueServer controls" src={adding ? '/qserver#add' : '/qserver'} className="qserver-frame" />}
        {page === 'Control help' && <Help staff={staff} proposal={helpStatus?.proposal} />}
        <div className="acquisition" hidden={page === 'QueueServer' || page === 'Control help'}>
          {(staff || !state?.connected || Object.keys(state?.errors || {}).length > 0) && (page !== 'Beam setup' || !state?.connected) && <div className="status" role="status">
            {state?.connected
              ? `Manager: ${state.manager} · RE: ${state.re || '—'} · Worker: ${state.environment || '—'} · Pending: ${state.count} · Running: ${state.running || 'none'}`
              : error || 'QueueServer disconnected'}
            {Object.entries(state?.errors || {}).map(([key, msg]) => (
              <span key={key}> · {key}: {msg} (data unavailable)</span>
            ))}
          </div>}
          <div hidden={page !== 'Experiment'}>
            <Guard name={page}><Experiment state={state} measuring={measuring} draftSample={draftSample} openAddItem={() => { setAdding(true); navigate('QueueServer'); }} bookmarks={bookmarks} acquire={request} /></Guard>
          </div>
          <div hidden={page !== 'Alignment'}>
            <Guard name={page}><Alignment state={state} bookmarks={bookmarks} staff={staff} active={page === 'Alignment'} request={request} usePoll={usePoll} /></Guard>
          </div>
          {page === 'Sample exchanger' && <Guard name={page}><Exchanger state={state} staff={staff} bookmarks={bookmarks} /></Guard>}
          {page === 'Beam setup' && staff && <Guard name={page}><BeamSetup state={state} staff={staff} /></Guard>}
          {page === 'Environment' && <Guard name={page}><Environment state={state} staff={staff} request={request} /></Guard>}
          {page === 'Camera' && <Guard name={page}><>
            {state?.bookmarks_enabled && <CheckPositions list={placing.list} holder={bookmarks.holders?.find(h => h.id === bookmarks.mounted)?.name} going={state.command?.plan === 'load_sample' && ['sending', 'accepted'].includes(state.command.state)}
              measure={(chosen) => { bookmarks.setMarked(chosen); setMeasuring((n) => n + 1); navigate('Experiment'); }} edit={bookmarks.edit} request={request} why={placing.list.some(hasPosition) ? recallBlocker(state, placing.list.find(hasPosition), bookmarks.mounted) : ''}
              place={(id) => { placing.choose(id); setWish({ what: 'place' }); }} />}
            {state?.bookmarks_enabled && <TurnBar bookmarks={bookmarks} request={request} />}
            <Camera state={state} bookmarks={bookmarks} staff={staff} placing={placing} wish={wish} /></></Guard>}
          {page === 'Samples' && <Guard name={page}><Samples bookmarks={bookmarks} request={request} enabled={state?.bookmarks_enabled} measure={(chosen) => { bookmarks.setMarked(chosen); setMeasuring((n) => n + 1); navigate('Experiment'); }}
            camera={(what) => { if (what === 'place') placing.resume(); setWish({ what, at: Date.now() }); navigate('Camera'); }} /></Guard>}
        </div>
      </main>
    </>
  );
}
