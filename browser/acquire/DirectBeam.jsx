import React, { useEffect, useState } from 'react';

const renewStaff = () => window.dispatchEvent(new Event('smi:staff-renew'));

export async function openFastShutter(post, setBusy, setProblem) {
  if (!window.confirm('Is the YAG in, or is the beamline otherwise safe for the direct beam?\n\nThe fast shutter stays open until you close it, or for 30 minutes. '
    + 'Until then there are no SAXS or WAXS images, the queue does not start and no sample is moved into the beam. Moving the stages by hand still works.')) return;
  setBusy(true);
  renewStaff();
  setProblem('');
  const problem = await post('direct-beam', { action: 'open', confirmed: true });
  if (problem) setProblem(`The fast shutter was not opened: ${problem}`);
  setBusy(false);
}

// A light that nobody can miss while the fast shutter is held open. It follows the shutter, not only the button.
export default function DirectBeam({ status, queue, staff, request }) {
  const [busy, setBusy] = useState(false), [notice, setNotice] = useState(''), [stray, setStray] = useState(false), [now, setNow] = useState(Date.now());
  const mode = status?.direct_beam, open = status?.shutters?.fast === 'open';
  const lonely = open && !mode && queue?.idle === true && !status.scan;
  useEffect(() => {
    if (!lonely) return setStray(false);
    const timer = setTimeout(() => setStray(true), 5000); // not for the shutter's own movement around an image
    return () => clearTimeout(timer);
  }, [lonely]);
  useEffect(() => {
    if (!mode) return;
    setNow(Date.now());
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [Boolean(mode)]);
  if (!mode && !stray) return notice ? <div className="direct-beam-note" role="alert">{notice}</div> : null;
  async function send(action) {
    setBusy(true);
    setNotice('');
    try {
      await request('direct-beam', undefined, 'POST', { action });
      if (action === 'renew') renewStaff();
    } catch (err) {
      setNotice(err.message);
    } finally {
      setBusy(false);
    }
  }
  const left = mode && Math.max(0, mode.until * 1000 - now), clock = left == null ? '' : `${Math.floor(left / 60000)}:${String(Math.floor(left / 1000) % 60).padStart(2, '0')}`;
  const soon = mode && left < 5 * 60000, late = mode && now > mode.until * 1000 + 15000;
  return <div className={`direct-beam ${soon ? 'soon' : ''}`} role="alert" aria-label="Fast shutter open">
    <i className="lamp" aria-hidden="true" />
    <strong>{mode && status.shutters?.fast === 'closed' ? 'DIRECT BEAM MODE' : 'FAST SHUTTER OPEN'}</strong>
    <span>{!mode ? 'It is open although no scan runs, and nobody recorded it.' : late ? <b>It should have closed by now. Close it here. If that does not work, the worker is not running: close it in Phoebus.</b> : <>Direct beam for alignment. No SAXS, WAXS, queue or sample changes. It closes in <b role="timer">{clock}</b>.</>}</span>
    <button className="primary" disabled={busy} onClick={() => send('close')}>Close the fast shutter</button>
    {mode && staff && <button disabled={busy} onClick={() => send('renew')}>30 more minutes</button>}
    {mode?.problem && staff && <button disabled={busy} onClick={() => window.confirm('Have you looked at the shutter itself, and is it closed?\n\nThis ends the direct beam mode although its readback does not say that it is closed.') && send('clear')}>I have seen that it is closed…</button>}
    {(mode?.problem || notice) && <em>{mode?.problem || notice}</em>}
  </div>;
}
