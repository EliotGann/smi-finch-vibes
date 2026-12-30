import React, { useState } from 'react';
import { STRAY } from './QueueBar';
import { openRun } from '../windows';
import { details, hasPosition, poseOf } from './sampleData';

const KINDS = { image: 'One image', line_x: 'Line in X', line_y: 'Line in Y', grid: 'Grid' };
const KIND_HELP = { image: 'A single image', line_x: 'Images along a line, left and right in the picture', line_y: 'Images along a line, up and down in the picture', grid: 'Images on a grid of spots' };
const DETECTORS = { saxs: 'SAXS (pil2M): small angles, the far detector', waxs: 'WAXS (pil900KW): wide angles, the near detector', both: 'Both detectors for every image' };
export const FIRST = { kind: 'image', q: 'both', where: 'here', name: '', width: '100', height: '100', nx: '5', ny: '5', exposure: '' };

// The scan as numbers, for the picture and the server.
export const asNumbers = (s) => ({ ...s, width: +s.width, height: +s.height, nx: +s.nx, ny: +s.ny });

function Outcome({ command }) {
  if (!['count', 'camera_snapshot', 'scan', 'rel_scan', 'grid_scan', 'rel_grid_scan'].includes(command?.plan)) return null;
  const text = command.state === 'finished' ? (command.outcome === 'completed' ? 'Done.' : `Did not work: ${command.message || command.outcome}`)
    : ['accepted', 'sending'].includes(command.state) ? 'Measuring…' : `${command.state} ${command.message || ''}`;
  return <p role="status">{text} {command.run_uids?.slice(-1).map((uid) => <button key={uid} className="primary" title="Shows this scan in the Analysis window" onClick={() => openRun(uid)}>View</button>)}</p>;
}

// Images, lines and grids around the present position, a clicked spot or listed samples. An image here is the same run
// as the %snaps, %snapw and %snapsw console commands.
export default function QuickScan({ scan, set, spot, samples, marked, setMarked, caps, ready, connected, closed, stray, command, takeCameras, run, notice }) {
  const [busy, setBusy] = useState(false);
  const { kind, q, where, name } = scan, line = kind.startsWith('line');
  const placed = samples.filter(hasPosition), chosen = placed.filter((s) => marked.some((m) => m.id === s.id));
  const points = kind === 'grid' ? scan.nx * scan.ny : kind === 'image' ? 1 : +scan.nx;
  const has = (plan) => caps?.plans.includes(plan);
  const noExposure = caps && !has('det_exposure_time') && 'Exposure: not allowed for this login.';
  const wrong = !connected ? 'Waiting for the queue connection.' : where !== 'samples' && !name.trim() && kind !== 'image' ? 'Give the scan a name.'
    : where === 'samples' && !chosen.length ? 'Choose samples.' : where === 'spot' && !spot ? 'Click the centre in the picture.'
      : kind !== 'image' && !(+scan.width > 0 && Number.isInteger(+scan.nx) && scan.nx >= 2) ? 'Enter a length above 0 and at least 2 points.'
        : kind === 'grid' && !(+scan.height > 0 && Number.isInteger(+scan.ny) && scan.ny >= 2) ? 'Enter a height above 0 and at least 2 points.'
          : points > 1000 ? `${points} points are too many. Use at most 1000.`
            : scan.exposure !== '' && !(+scan.exposure > 0 && +scan.exposure <= 3600) ? 'Enter an exposure above 0 and up to 3600 s, or empty it.' : '';
  const canNow = where === 'here' || (where === 'spot' && kind !== 'image');
  const asPlace = (s) => ({ id: s.id, holder_id: s.holder_id, updated: s.updated, name: s.name, project: s.md?.project_name || '', metadata: details(s) });
  const tag = where === 'samples' ? null : samples.find((s) => s.name === name.trim());
  async function send(now) {
    if (now && stray && !window.confirm(STRAY)) return;
    if (now && closed && !window.confirm('The photon shutter is closed, so the detectors see no beam. Measure anyway?')) return;
    setBusy(true);
    await run({ now, scan: { ...asNumbers(scan), exposure: scan.exposure === '' ? null : +scan.exposure, name: name.trim() || (where === 'samples' ? '' : 'snapshot'), spot: where === 'spot' ? spot : null,
      tag: tag ? asPlace(tag) : null,
      samples: where === 'samples' ? chosen.map((s) => ({ ...asPlace(s), at: [poseOf(s).piezo_x, poseOf(s).piezo_y] })) : [] } });
    setTimeout(() => setBusy(false), 700); // a double click adds one
  }
  const field = (key, label, unit, more) => <label>{label} <input type="number" step="any" min="0" value={scan[key]} aria-label={`${label}${unit ? ` (${unit})` : ''}`}
    onChange={(e) => set({ [key]: e.target.value })} {...more} />{unit && ` ${unit}`}</label>;
  return <section className="quick-scan" aria-label="Quick scan">
    <h3>Quick scan</h3>
    <div className="choices" role="group" aria-label="Kind of scan">{Object.entries(KINDS).map(([k, text]) =>
      <button key={k} type="button" aria-pressed={kind === k} title={KIND_HELP[k]} onClick={() => set({ kind: k })}>{text}</button>)}</div>
    <label title="Around here: the stage returns to where it was. Around samples: it visits each listed sample">Where <select aria-label="Where to scan" value={where} onChange={(e) => set({ where: e.target.value })}>
      <option value="here">{kind === 'image' ? 'here, where the stage is' : 'around here, then back'}</option>
      <option value="spot">{kind === 'image' ? 'at a spot I click' : 'around a spot I click'}</option>
      <option value="samples">{kind === 'image' ? 'at samples' : 'around samples'}</option></select></label>
    {where === 'spot' && <small>{spot ? 'Centre chosen. Click again to change it.' : 'Now click the centre in the picture.'}</small>}
    {where === 'samples' && <>
      <div className="quick-samples">{placed.map((s) => <label key={s.id}><input type="checkbox" checked={chosen.includes(s)}
        onChange={(e) => setMarked(e.target.checked ? [...marked, s] : marked.filter((m) => m.id !== s.id))} /> {s.name}</label>)}
        {!placed.length && <small>No sample of the bar or holder on the stage has a position yet.</small>}</div>
      {chosen.some((s) => s.md?.to_confirm) && <small>◐ Some positions were worked out and are not yet confirmed.</small>}
      {placed.length > 1 && <button type="button" onClick={() => setMarked(chosen.length === placed.length ? [] : placed)}>{chosen.length === placed.length ? 'Choose none' : `Choose all ${placed.length}`}</button>}
    </>}
    {where !== 'samples' && <label>Name <input aria-label="Name of the quick scan" value={name} maxLength={128} placeholder={kind === 'image' ? 'snapshot' : ''} onChange={(e) => set({ name: e.target.value })} list="quick-names" />
      <datalist id="quick-names">{samples.map((s) => <option key={s.id} value={s.name} />)}</datalist></label>}
    {tag && <small>Recorded as the listed sample {tag.name}.</small>}
    {line && <div className="sizes">{field('width', 'Length', 'µm')}{field('nx', 'Points', '', { step: 1, min: 2 })}</div>}
    {kind === 'grid' && <><div className="sizes">{field('width', 'Width X', 'µm')}{field('nx', 'Points X', '', { step: 1, min: 2 })}</div>
      <div className="sizes">{field('height', 'Height Y', 'µm')}{field('ny', 'Points Y', '', { step: 1, min: 2 })}</div></>}
    <div className="sizes exposure"><div className="choices" role="group" aria-label="Detectors">{[['saxs', 'SAXS'], ['waxs', 'WAXS'], ['both', 'Both']].map(([k, text]) =>
      <button key={k} type="button" aria-pressed={q === k} title={DETECTORS[k]} onClick={() => set({ q: k })}>{text}</button>)}</div>
    <label title={noExposure || 'How long each SAXS and WAXS image is exposed. Empty keeps what the detectors have now.'}>Exposure <input type="number" step="any" min="0" max="3600"
      value={scan.exposure} placeholder="now" disabled={!!noExposure} aria-label="Detector exposure (s)" onChange={(e) => set({ exposure: e.target.value })} /> s</label></div>
    <div className="actions">
      {canNow && <button type="button" className="primary" disabled={busy || !ready || !!wrong || !has(kind === 'image' ? 'count' : where === 'here' ? (kind === 'grid' ? 'rel_grid_scan' : 'rel_scan') : kind === 'grid' ? 'grid_scan' : 'scan')}
        title="Runs it now. Possible when nothing else is running" onClick={() => send(true)}>Measure now</button>}
      <button type="button" className={canNow ? '' : 'primary'} disabled={busy || !!wrong} title="Adds it behind what waits. Press Start in the queue bar to run the queue" onClick={() => send(false)}>Add to the queue{where === 'samples' && chosen.length > 1 ? ` (${chosen.length} scans)` : ''}</button>
      <button type="button" disabled={!ready || !has('camera_snapshot')} title="Saves both camera pictures as a run" onClick={takeCameras}>Save camera pictures</button>
    </div>
    {wrong && <small role="status">{wrong}</small>}
    <small>{points > 1 && `${points} images. `}{noExposure || `${scan.exposure !== '' && !wrong ? `Sets the exposure to ${+scan.exposure} s first. ` : ''}Does not open the shutter.`}{where === 'spot' && kind !== 'image' && ' “Measure now” leaves the stage at the last point.'}</small>
    {notice && <p role="status">{notice}</p>}
    <Outcome command={command} />
  </section>;
}
