import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { request, usePoll } from './acquire/app';
import LoginPanel from './acquire/LoginPanel';
import DirectBeam from './acquire/DirectBeam';
import BeamstopReminder from './acquire/BeamstopReminder';
import ExchangeBanner from './acquire/ExchangeBanner';
import QueueBar, { itemText } from './acquire/QueueBar';
import { RunLabels } from './acquire/panels';
import { followScans } from './windows';

const SHUTTERS = [['front_end', 'Front end'], ['photon', 'Photon'], ['fast', 'Fast']];
const SHUTTER_HELP = { front_end: 'The first shutter, at the wall of the ring. Staff and the accelerator control it', photon: 'The shutter that lets the beam into the hutch. Open it on the Camera page or with the queue', fast: 'The quick shutter that opens only while an image is taken' };
const CHAMBER = { pumped: 'Ready', vented: 'Vented', pumping: 'Pumping', venting: 'Venting',
  between: 'Not ready', failed: 'Problem', cancelled: 'Pump cancelled', unknown: 'Unknown' };
const show = (value, digits, unit) =>
  Number.isFinite(value) ? `${Number(value.toPrecision(digits))}${unit}` : '—';

// The beam is drawn as far as the first shutter that is not open.
function Shutters({ shutters = {} }) {
  const blocked = SHUTTERS.findIndex(([key]) => shutters[key] !== 'open');
  return <svg viewBox="0 0 120 32" className="status-shutters" aria-hidden="true">
    <path className="beam" d={`M0 16H${blocked < 0 ? 120 : 20 + blocked * 40}`} />
    {SHUTTERS.map(([key], i) => {
      const x = 20 + i * 40, state = shutters[key] || 'unknown';
      return <g key={key} className={`gate ${state}`}>
        {state === 'open' ? <path d={`M${x - 4} 1h8v9h-8zM${x - 4} 22h8v9h-8z`} />
          : <path d={`M${x - 4} 1h8v30h-8z`} />}
        {state === 'unknown' && <text x={x} y="21">?</text>}
      </g>;
    })}
  </svg>;
}

function Ring({ on }) {
  return <svg viewBox="0 0 32 32" className={`status-ring ${on ? 'on' : ''}`} aria-hidden="true">
    <circle cx="16" cy="16" r="11" /><path d="M16 5h15" />
  </svg>;
}

function Chamber({ state }) {
  return <svg viewBox="0 0 32 32" className={`status-chamber ${state}`} aria-hidden="true">
    <rect x="4" y="7" width="24" height="18" rx="7" />
    {state === 'pumping' && <path d="M16 11v9m-4-4 4 4 4-4" />}
    {state === 'venting' && <path d="M16 21v-9m-4 4 4-4 4 4" />}
    {['failed', 'cancelled'].includes(state) && <path d="M16 11v6m0 3v1" />}
  </svg>;
}

// A popup stays inside the window, whichever row of the bar its button is on.
function Details({ children }) {
  const box = useRef(null);
  useLayoutEffect(() => {
    const el = box.current;
    el.style.left = '0px';
    const { left, right } = el.getBoundingClientRect();
    el.style.left = `${Math.max(8 - left, Math.min(0, window.innerWidth - 8 - right))}px`;
  });
  return <div className="status-details" ref={box}>{children}</div>;
}

function detectorState(text) {
  if (text == null) return 'unknown';
  if (text === 'Idle') return 'idle';
  return /error|fault|disconnect|abort/i.test(text) ? 'error' : 'busy';
}

export default function StatusBar({ navigate, staff, onExchanger }) {
  const [status, error] = usePoll('beamline-status', 2000);
  useEffect(() => onExchanger?.(Boolean(status?.exchange?.configured)), [status?.exchange?.configured]); // eslint-disable-line react-hooks/exhaustive-deps
  const [queue] = usePoll('state', 1000);
  const [open, setOpen] = useState('');
  const bar = useRef(null);
  useEffect(() => {
    if (!open) return;
    const close = (e) => {
      if (e.key === 'Escape' || (e.type === 'pointerdown' && !bar.current.contains(e.target))) setOpen('');
    };
    document.addEventListener('keydown', close);
    document.addEventListener('pointerdown', close);
    return () => {
      document.removeEventListener('keydown', close);
      document.removeEventListener('pointerdown', close);
    };
  }, [open]);
  const s = status || {}, chamber = s.chamber || {}, detectors = s.detectors || {};
  const beam = s.ring_current > 1;
  const running = Boolean(queue?.running_uid);
  const closed = SHUTTERS.find(([key]) => s.shutters?.[key] === 'closed')?.[1];
  const lit = beam && SHUTTERS.every(([key]) => s.shutters?.[key] === 'open');
  const activity = !queue?.connected ? 'unknown' : queue.worker_open === false ? 'off'
    : queue.re === 'paused' ? 'paused' : running ? 'running' : 'idle';
  const activityText = { unknown: 'No connection', off: 'Worker closed', paused: 'Paused',
    running: 'Running', idle: 'Idle' }[activity];
  const since = s.scan?.since && (Date.now() - new Date(s.scan.since)) / 60000;
  const items = [
    ['ring', 'Ring and beam', <><Ring on={beam} />{beam || s.ring_current == null ? show(s.ring_current, 3, ' mA') : <b className="no-beam">No beam</b>}</>,
      [['Ring', s.ring_mode], ['Current', show(s.ring_current, 4, ' mA'), 'The electron current stored in the ring. No current, no X-ray beam'],
        ['Beam monitor (XBPM3)', show(s.beam_monitor, 3, ''), 'A detector that measures how much beam arrives near the sample']]],
    ['energy', 'Energy and attenuation', <>{show(s.energy / 1000, 5, ' keV')}
      <span className={s.attenuation > 1 ? 'attenuated' : ''}>{show(s.attenuation, 3, '×')}</span></>,
      [['Photon energy', show(s.energy, 6, ' eV'), 'The energy of the X-rays'], ['Beam reduced by', show(s.attenuation, 4, '×'), 'Foils in the beam weaken it. 1× means no foil'],
        ['WAXS arc', show(s.waxs_arc, 4, '°'), 'Where the wide-angle detector is. The beamstop moves with it']]],
    ['shutters', 'Shutters', <><Shutters shutters={s.shutters} />{lit ? 'Beam on sample' : closed ? `${closed} shutter closed` : 'Shutters unknown'}</>,
      SHUTTERS.map(([key, name]) => [name, s.shutters?.[key] || 'unknown', SHUTTER_HELP[key]])],
    ['chamber', 'Sample chamber', <><Chamber state={chamber.state || 'unknown'} />{CHAMBER[chamber.state] || 'Unknown'}</>,
      [['State', CHAMBER[chamber.state] || 'Unknown'], ['Pressure', show(chamber.pressure, 3, ' torr')],
        ['Step', chamber.step], ['Problem', chamber.error], ['Warning', chamber.warning]],
      navigate && <button onClick={() => { setOpen(''); navigate('Environment'); }}>Pump or vent</button>],
    ...[['linkam', 'Linkam'], ['lakeshore', 'Lakeshore']].filter(([k]) => Number.isFinite(s[k]?.temperature))
      .filter(([k], i, all) => s[k].heating || (!i && !all.some(([other]) => s[other].heating))) // room for one; Environment has both
      .map(([k, name]) => [k, `Heating stage (${name})`,
      <>{k === 'linkam' ? 'Heater' : name} {show(s[k].temperature, 3, ' °C')}{s[k].heating && <span className="status-project">→ {show(s[k].setpoint, 3, ' °C')}</span>}</>,
      [['Temperature', show(s[k].temperature, 4, ' °C')], ['Target', s[k].heating ? show(s[k].setpoint, 4, ' °C') : 'Off'], ...(k === 'linkam' ? [['Rate', show(s[k].rate, 3, ' °C/min')]] : [])],
      navigate && <button onClick={() => { setOpen(''); navigate('Environment'); }}>Heating settings</button>]),
    ['scan', 'Scan', <><i className={`status-dot ${activity}`} />{activityText}</>,
      [['Plan', running ? queue.running : 'none'], ['Sample', s.scan?.sample_name],
        ['Scan number', s.scan?.scan_id], ['Running for', since > 0 ? `${since.toFixed(0)} min` : null],
        ['Waiting in queue', queue?.count]],
      <>{running && <button onClick={followScans}>Watch in Analysis</button>}
        {navigate && <button onClick={() => { setOpen(''); navigate('QueueServer'); }}>Open the queue</button>}</>],
    ['proposal', 'Proposal and project', <>{s.proposal || '—'}{s.project && <span className="status-project">{s.project}</span>}</>,
      [['Proposal', s.proposal], ['Title', s.proposal_title], ['PI', s.proposal_pi], ['Cycle', s.cycle],
        ['Project', s.project]],
      navigate && <><LoginPanel request={request} staff={staff} waiting={queue?.count} />
        <RunLabels status={s} request={request} /></>],
    ['detectors', 'Detectors', <>{[['saxs', 'SAXS'], ['waxs', 'WAXS']].map(([key, name]) =>
      <span key={key} className={`status-detector ${detectorState(detectors[key])}`}>{name}</span>)}</>,
      [['SAXS Pilatus 2M', detectors.saxs || 'No answer'], ['WAXS Pilatus 900KW', detectors.waxs || 'No answer']]],
  ];
  return <div className="control-top"><div className="status-bar" ref={bar} role="group" aria-label="Beamline status">
    {items.map(([key, name, face, rows, actions]) => {
      const known = rows.filter(([, value]) => value != null && value !== '');
      return <div key={key} className="status-item">
        <button aria-expanded={open === key} onClick={() => setOpen(open === key ? '' : key)}
          aria-label={`${name}: ${known.map(([label, value]) => `${label} ${value}`).join(', ')}`}
          title={known.map(([label, value]) => `${label}: ${value}`).join('\n')}>{face}</button>
        {open === key && <Details>
          <strong>{name}</strong>
          <dl>{known.map(([label, value, help]) => <React.Fragment key={label}><dt title={help}>{label}</dt><dd>{value}</dd></React.Fragment>)}</dl>
          {actions}
        </Details>}
      </div>;
    })}
    {s.problem && <span role="alert">{s.problem}</span>}
    {error && <span role="alert">Status unavailable: {error}</span>}
  </div>
  <DirectBeam status={status} queue={queue} staff={staff} request={request} />
  <ExchangeBanner status={status} navigate={navigate} staff={staff} />
  <BeamstopReminder status={status} staff={staff} navigate={navigate} />
  <QueueBar state={queue} status={status} navigate={navigate} staff={staff} /></div>;
}
