import React, { useState } from 'react';
import { usePoll } from './app';
import { openFastShutter } from './DirectBeam';

const BUSY = ['sending', 'accepted', 'unknown'];

function outcome(command) {
  if (command.state === 'accepted') return 'Sent…';
  if (command.state === 'finished') return command.outcome === 'completed' ? 'Done' : `Did not work: ${command.message}`;
  return `${command.state} ${command.message || ''}`;
}

export function Shutter({ status, state, post, staff }) {
  const [asking, setAsking] = useState(false), [busy, setBusy] = useState(false), [problem, setProblem] = useState('');
  // The plans show how new the worker is: move_stages came after the direct beam mode, whose functions it does not list.
  const old = Boolean(state?.capabilities?.plans) && !state.capabilities.plans.includes('move_stages');
  const position = status?.shutters?.photon, controls = state?.controls;
  const running = state?.running_uid && state.re !== 'paused';
  async function send(body) {
    setAsking(false);
    setBusy(true);
    await post('shutter', body);
    setBusy(false);
  }
  return <div className="shutter-control" role="group" aria-label="Photon shutter">
    <strong className={position}>Photon shutter {position || 'unknown'}</strong>
    {position !== 'open' && <button disabled={busy || running || !state?.connected} title={running ? 'Pause the scan first' : ''}
      onClick={() => send({ action: 'open' })}>Open shutter</button>}
    {position !== 'closed' && !asking && <button disabled={busy || controls?.closing || !state?.connected}
      onClick={() => (running ? setAsking(state.running_uid) : send({ action: 'close' }))}>Close shutter</button>}
    {asking && <>
      <button onClick={() => send({ action: 'close', when: 'now', expected: asking })}>Now, and stop the scan</button>
      <button onClick={() => send({ action: 'close', when: 'after', expected: asking })}>After this step, and pause the scan</button>
      <button onClick={() => setAsking(false)}>Keep open</button>
    </>}
    {staff && !status?.direct_beam && <button className="risky" disabled={busy || old || !state?.connected || !state.idle}
      title={old ? 'The worker runs an older profile without this' : state?.idle ? 'Hold the fast shutter open to see the direct beam' : 'Stop the scan first'} onClick={() => openFastShutter(post, setBusy, setProblem)}>Open the fast shutter…</button>}
    {staff && old && <small>The fast shutter cannot be opened from here yet: the worker needs the new profile.</small>}
    {problem && <span role="alert">{problem}</span>}
    <small role="status">{busy ? 'Working…' : controls?.closing ? 'Closing after this step…' : controls?.message}</small>
  </div>;
}

// For everybody: after a pump-down the detector sometimes does not start by itself.
export function StartWaxs({ status, state, post }) {
  const offered = state?.capabilities?.plans?.includes('startWAXS'), pumped = status?.chamber?.state === 'pumped';
  const mine = state?.command?.plan === 'startWAXS' ? state.command : null, going = mine && BUSY.includes(mine.state);
  const why = !state?.connected ? 'The queue server is not connected.' : !offered ? 'The worker does not offer startWAXS.' : !pumped ? 'Only while the chamber is pumped.'
    : going ? 'Starting. This can take two minutes.' : !state.idle || BUSY.includes(state.command?.state) ? 'Wait until nothing runs.' : '';
  return <div className="start-waxs"><button disabled={Boolean(why)} onClick={() => window.confirm('Restart the WAXS detector?\n\nIt takes up to two minutes. Nothing can be measured or moved meanwhile.')
    && post('chamber', { action: 'start_waxs' })}>Restart the WAXS detector</button> <small role="status">{why || (mine ? outcome(mine) : '')}</small></div>;
}

function Chamber({ status, state, staff, post }) {
  const chamber = status?.chamber || {}, active = ['pumping', 'venting'].includes(chamber.state);
  const waiting = state?.running_uid || state?.count > 0;
  const plans = state?.capabilities?.plans || [];
  const command = /^start_(pump|vent)$/.test(state?.command?.plan) ? state.command : null;
  const button = (action, queue) => {
    const name = action === 'pump' ? 'Pump' : 'Vent';
    const text = queue ? `${name} after the queue, then pause` : `${name} now`;
    return <button key={text} className={action === 'vent' ? 'risky' : ''} disabled={!state?.connected || !plans.includes(`start_${action}`) || (!queue && (active || !state.idle || BUSY.includes(state.command?.state)))}
      onClick={() => window.confirm(`${text}?${action === 'vent' ? ' Check that the sample and heater are safe for air.' : ' Check that the chamber door is closed.'}`)
        && post('chamber', { action, queue })}>{text}</button>;
  };
  return <section aria-label="Sample chamber">
    <h3>Sample chamber</h3>
    <p className={`chamber-state ${chamber.state}`}><strong>{{ pumped: 'Ready for scans', vented: 'Vented',
      pumping: 'Pumping', venting: 'Venting', between: 'Not ready', failed: 'Problem', cancelled: 'Pump cancelled' }[chamber.state] || 'Unknown'}</strong>
      {' '}{Number.isFinite(chamber.pressure) ? `${chamber.pressure.toPrecision(2)} torr` : ''}</p>
    {active && <p>{chamber.step}{chamber.elapsed_s > 0 && ` · ${Math.round(chamber.elapsed_s / 60)} min`}. Sample moves and cameras still work.</p>}
    {chamber.error && <p role="alert">{chamber.error} Ask beamline staff or the beamline agent before trying again.</p>}
    {chamber.warning && <p role="alert">{chamber.warning}</p>}
    <div className="actions">
      {['vent', 'pump'].flatMap(action => [button(action, false), waiting && button(action, true)])}
      {chamber.state === 'pumping' && <button onClick={() => window.confirm('Cancel the pump? The turbo stops; the chamber is not vented.')
        && post('chamber', { action: 'cancel' })}>Cancel pump</button>}
      {staff && ['failed', 'cancelled'].includes(chamber.state) && <button onClick={() => post('chamber', { action: 'clear' })}>Staff: allow scans again</button>}
    </div>
    <StartWaxs status={status} state={state} post={post} />
    {command && <small role="status">{command.value}: {outcome(command)}</small>}
  </section>;
}

function Trend({ points }) {
  const known = points.filter(p => p[1] != null || p[2] != null);
  if (known.length < 2) return <small>The temperature trend appears here.</small>;
  const values = known.flatMap(p => [p[1], p[2]]).filter(v => v != null);
  const low = Math.min(...values) - 1, high = Math.max(...values) + 1, start = known[0][0], span = known.at(-1)[0] - start || 1;
  const line = i => known.filter(p => p[i] != null).map(p => `${(600 * (p[0] - start)) / span},${180 - (180 * (p[i] - low)) / (high - low)}`).join(' ');
  return <figure className="trend">
    <svg viewBox="0 0 600 180" preserveAspectRatio="none" role="img" aria-label="Heating stage temperature trend">
      <polyline className="setpoint" points={line(2)} /><polyline points={line(1)} /></svg>
    <figcaption>{low.toFixed(0)} to {high.toFixed(0)} °C · last {Math.max(1, Math.round(span / 60))} min · dashed: setpoint</figcaption>
  </figure>;
}

// A heating stage that is not used is ignored everywhere, for everybody, until somebody uses it again.
function Used({ name, heater, now, post, children }) {
  if (now?.used === false) return <section aria-label={name}><h3>Heating stage ({name})</h3><p>Not in use, so Finch ignores it.</p>
    <div className="actions"><button onClick={() => post('heater-use', { heater, use: true })}>Use it</button></div></section>;
  return <div className="heater-used">{children}<button className="quiet-link" title="It disappears from the status bar and the plans, in all windows, until somebody uses it again"
    onClick={() => (!now?.heating || window.confirm(`${name} is still on.\n\nFinch would ignore it, but it keeps heating. Turn it off first if it should be off.\n\nIgnore it anyway?`)) && post('heater-use', { heater, use: false })}>{name} is not in use</button></div>;
}

function Linkam({ status, state, post }) {
  const [temperature, setTemperature] = useState(''), [rate, setRate] = useState('');
  const [trend] = usePoll('linkam-trend', 5000);
  const linkam = status?.linkam || {}, present = Number.isFinite(linkam.temperature);
  const plans = state?.capabilities?.plans || [];
  const valid = temperature.trim() !== '' && Number.isFinite(+temperature) && +rate > 0;
  const free = state?.connected && state.idle && !BUSY.includes(state.command?.state);
  const command = /^linkam_/.test(state?.command?.plan) ? state.command : null;
  const body = { temperature: +temperature, rate: +rate };
  return <section aria-label="Linkam">
    <h3 title="The heating and cooling stage for samples">Heating stage (Linkam)</h3>
    {present ? <p><strong>{linkam.temperature.toFixed(1)} °C</strong> → {linkam.setpoint} °C at {linkam.rate} °C/min · {linkam.heating ? 'on' : 'off'}</p>
      : <p>Not connected: it reports no temperature.</p>}
    <Trend points={trend || []} />
    <div className="actions">
      <label>Temperature (°C) <input type="number" step="any" value={temperature} onChange={e => setTemperature(e.target.value)} /></label>
      <label>Rate (°C/min) <input type="number" min="0" step="any" value={rate} onChange={e => setRate(e.target.value)} /></label>
      <button disabled={!present || !valid || !free || !plans.includes('linkam_set')} onClick={() => window.confirm(`Heat or cool to ${body.temperature} °C at ${body.rate} °C/min now?`) && post('linkam', body)}>Set now</button>
      <button disabled={!valid || !state?.connected || !plans.includes('linkam_set')} onClick={() => post('linkam', { ...body, queue: true })}>Add to queue</button>
      <button disabled={!free || !plans.includes('linkam_off')} onClick={() => post('linkam', { off: true })}>Turn off</button>
    </div>
    {(temperature || rate) && !valid && <small role="status">Enter a temperature in °C and a rate above 0 °C/min.</small>}
    <small>Sets the target and returns. It does not wait for the temperature.</small>
    {command && <small role="status">{command.value}: {outcome(command)}</small>}
  </section>;
}

function Lakeshore({ status, state, post }) {
  const [temperature, setTemperature] = useState(''), [trend] = usePoll('lakeshore-trend', 5000);
  const now = status?.lakeshore || {}, present = Number.isFinite(now.temperature), plans = state?.capabilities?.plans || [];
  const valid = temperature.trim() !== '' && Number.isFinite(+temperature), can = plans.includes('lakeshore_set');
  const free = state?.connected && state.idle && !BUSY.includes(state.command?.state);
  const command = /^lakeshore_/.test(state?.command?.plan) ? state.command : null;
  return <section aria-label="Lakeshore">
    <h3 title="The heating stage on the Lakeshore controller">Heating stage (Lakeshore)</h3>
    {present ? <p><strong>{now.temperature.toFixed(1)} °C</strong> → {now.setpoint} °C · {now.heating ? 'on' : 'off'}</p> : <p>Not connected: it reports no temperature.</p>}
    {present && <Trend points={trend || []} />}
    {present && <div className="actions">
      <label>Temperature (°C) <input type="number" step="any" aria-label="Lakeshore temperature (°C)" value={temperature} onChange={e => setTemperature(e.target.value)} /></label>
      <button disabled={!valid || !free || !can} onClick={() => window.confirm(`Heat or cool to ${+temperature} °C now?`) && post('lakeshore', { temperature: +temperature })}>Set now</button>
      <button disabled={!valid || !state?.connected || !can} onClick={() => post('lakeshore', { temperature: +temperature, queue: true })}>Add to queue</button>
      <button disabled={!free || !can} onClick={() => post('lakeshore', { off: true })}>Turn off</button></div>}
    {present && <small>How fast it goes is set at the controller.</small>}
    {command && <small role="status">{command.value}: {outcome(command)}</small>}
  </section>;
}

export function Environment({ state, staff, request }) {
  const [status, error] = usePoll('beamline-status', 2000);
  const [problem, setProblem] = useState('');
  async function post(path, body) {
    setProblem('');
    try {
      await request(path, undefined, 'POST', body);
    } catch (err) {
      setProblem(err.message);
    }
  }
  return <div className="environment">
    {(problem || error) && <p role="alert">{problem || error}</p>}
    {state?.controls?.message && <p role="status">{state.controls.message}</p>}
    <Chamber {...{ status, state, staff, post }} />
    <Used name="Linkam" heater="linkam" now={status?.linkam} post={post}><Linkam {...{ status, state, post }} /></Used>
    <Used name="Lakeshore" heater="lakeshore" now={status?.lakeshore} post={post}><Lakeshore {...{ status, state, post }} /></Used>
  </div>;
}

function Rename({ path, field, label, button, placeholder, request, question }) {
  const [value, setValue] = useState(''), [notice, setNotice] = useState(''), [busy, setBusy] = useState(false);
  return <form onSubmit={async e => {
    e.preventDefault();
    if (question && !window.confirm(question(value.trim()))) return;
    setBusy(true);
    setNotice('Changing…');
    try {
      setNotice((await (await request(path, undefined, 'POST', { [field]: value })).json()).message);
      setValue('');
    } catch (err) {
      setNotice(err.message);
    } finally {
      setBusy(false);
    }
  }}>
    <input aria-label={label} value={value} placeholder={placeholder} maxLength={100} onChange={e => setValue(e.target.value)} />
    <button disabled={busy || !value.trim()}>{button}</button>
    <small role="status">{notice}</small>
  </form>;
}

export function RunLabels({ status, request }) {
  return <>
    <Rename path="project" field="name" label="New project name" button="Change project" placeholder={status.project || 'Project name'} request={request} />
  </>;
}
