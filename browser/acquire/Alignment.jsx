import React, { useEffect, useState } from 'react';
import { usePassing } from './usePassing';
import AlignScan, { FIRST as SCAN } from './AlignScan';
import PeakView from './PeakView';
import QuickScan, { FIRST as QUICK } from './QuickScan';
import { directBeamOn, motorName, spanOf, startRange, strayed, unitOf } from './alignTools';

const idleOf = (command) => !['sending', 'accepted', 'unknown'].includes(command?.state);
const moved = (command) => !['mv', 'mvr'].includes(command?.plan) ? '' : command.state === 'finished'
  ? (command.outcome === 'completed' ? 'Moved.' : `Did not move: ${command.message || command.outcome}`) : idleOf(command) ? `${command.state} ${command.message || ''}` : 'Moving…';

// Every control that finds where the sample is: a small on-axis camera, line scans of any motor, and the last scan with what was found in it.
export default function Alignment({ state, bookmarks, staff, active, request, usePoll }) {
  const [setup] = usePoll(active ? 'alignment-setup' : null, 4000);
  const [info, error] = usePoll(active ? 'alignment-result' : null, 2000);
  const [beamline] = usePoll(active ? 'beamline-status' : null, 3000);
  const [scope] = usePoll(active ? 'microscope-status' : null, 2000);
  const [url] = usePoll(active ? 'frame' : null, 1000, true);
  const [form, setForm] = useState(SCAN), [quick, setQuick] = useState(QUICK), [spot, setSpot] = useState(null);
  const [receipt, setReceipt] = useState(null), [pending, setPending] = useState(false), [notice, setNotice] = useState(''), [quickNotice, setQuickNotice] = usePassing();
  const set = (change) => setForm((now) => ({ ...now, ...change }));
  const allowed = (setup?.motors || []).filter((m) => m.user || staff);
  useEffect(() => {
    if (!setup) return;
    const reading = setup.detectors.find((d) => d.key === 'pin_diode' && !d.why) || setup.detectors.find((d) => !d.why);
    setForm((now) => {
      const fits = allowed.some((m) => m.device === now.device), first = allowed.find((m) => m.device === 'sample_piezo_y') || allowed[0];
      return { ...now, detector: now.detector || reading?.key || '', ...(fits ? {} : { device: first?.device || '', width: startRange(first), first: null, uid: null }) };
    });
  }, [setup, staff]);
  const caps = state?.capabilities, command = receipt && (!state?.command || receipt.sent_at > state.command.sent_at) ? receipt : state?.command;
  const ready = Boolean(state?.connected && state?.idle && !pending && idleOf(command)), direct = directBeamOn(info);
  const shown = info?.result, device = info?.device, motor = setup?.motors.find((m) => m.device === device);
  const now = Number(scope?.pose?.[(device || '').replace(/^sample_/, '')] ?? NaN);
  const whyMove = !motor ? 'Finch cannot move the motor of this scan.' : !motor.user && !staff ? 'This motor needs staff tools.'
    : strayed(shown, now) ? 'The stage has moved since this scan. Scan again before moving by it.' : !ready ? 'Wait until the queue is idle.' : motor.group === 'huber' && !Number.isFinite(now) ? 'The position of the stage is unknown.' : '';
  const whyScan = !motor ? 'Finch cannot scan the motor of this scan.' : !motor.user && !staff ? 'This motor needs staff tools.' : '';
  async function post(path, body) {
    setPending(true);
    try {
      return await (await request(path, undefined, 'POST', body)).json();
    } catch (err) {
      setNotice(err.message);
    } finally {
      setPending(false);
    }
  }
  async function move(value) {
    const cmd = await post('alignment-move', { device, value, uid: shown.uid, staff });
    if (cmd) setReceipt(cmd);
    if (cmd) setNotice('');
    return Boolean(cmd);
  }
  async function runScan({ now: immediately, scan }) {
    setNotice(immediately ? '' : 'Adding…');
    try {
      const reply = await (await request('alignment-scan', undefined, 'POST', { now: immediately, staff, scan })).json();
      if (immediately) setReceipt(reply);
      else setNotice(reply.message);
    } catch (err) {
      setNotice(err.message);
    }
  }
  function scanFrom(value) {
    const width = +(spanOf(shown) / 4).toPrecision(2);
    set({ device, mode: 'rel', width: String(width), first: value, uid: shown.uid, detector: form.detector });
    setNotice('');
    document.querySelector('.align-scan')?.scrollIntoView({ block: 'nearest' });
  }
  function changeQuick(change) {
    setQuick((was) => ({ ...was, ...change }));
    setQuickNotice('');
    if ('where' in change) setSpot(null);
  }
  async function pickCenter(e) {
    if (quick.where !== 'spot') return;
    const img = e.currentTarget, r = img.getBoundingClientRect(), { naturalWidth: width, naturalHeight: height } = img;
    try {
      const params = new URLSearchParams({ x: ((e.clientX - r.left) * width) / r.width, y: ((e.clientY - r.top) * height) / r.height, width, height, stack: 'piezo' });
      setSpot((await (await request('scan-center?' + params)).json()).xy);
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
  const onStage = (bookmarks.samples || []).filter((s) => s.holder_id === bookmarks.mounted);
  const [w, h] = scope?.size || [1, 1];
  if (!active) return null; // the settings stay in this component, and the last scan is read again when the page is opened
  return <section className="alignment" aria-label="Alignment">
    {direct && <p className="direct-beam" role="status">The direct beam is on. SAXS and WAXS are not available now: read a beam monitor or the pin diode.</p>}
    <div className="alignment-page">
      <div className="alignment-form">
        <AlignScan {...{ setup, staff, form, set, now, ready, command, notice }} connected={state?.connected} run={runScan} />
      </div>
      <figure className="alignment-camera">
        {url ? <div className="frame"><img src={url} alt="On-axis camera" draggable={false} onClick={pickCenter} title={quick.where === 'spot' ? 'Click the centre of the quick scan' : undefined} />
          {scope?.center && <svg viewBox={`0 0 ${w} ${h}`} aria-hidden="true"><path d={`M${scope.center[0] - 40} ${scope.center[1]}h80M${scope.center[0]} ${scope.center[1] - 40}v80`} /></svg>}</div>
          : <p>Waiting for a camera picture…</p>}
        <figcaption>On-axis camera{quick.where === 'spot' ? ' · click the centre of the quick scan' : ''}</figcaption>
      </figure>
      <div className="alignment-result">
        <PeakView {...{ info, error, now, whyMove, whyScan }} name={motorName(motor)} unit={unitOf(motor)} move={move} scanFrom={scanFrom} />
        {moved(command) && <p role="status">{moved(command)}</p>}
      </div>
      <div className="alignment-quick">
        <QuickScan scan={quick} set={changeQuick} spot={spot} samples={onStage} marked={bookmarks.marked} setMarked={bookmarks.setMarked} caps={caps}
          ready={ready && !direct} connected={state?.connected} closed={beamline?.shutters?.photon === 'closed'} stray={beamline?.shutters?.fast === 'open' && !beamline.direct_beam && !beamline.scan} command={command} notice={quickNotice}
          run={runQuick} takeCameras={() => post('shot', { detectors: 'cameras' }).then((cmd) => cmd && setReceipt(cmd))} />
      </div>
    </div>
  </section>;
}
