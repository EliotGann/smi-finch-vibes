import React, { useState } from 'react';
import { request } from './app';

const STEP = 11; // the step of Beam setup where the beamstop is centred

// After a long move of the 2M in Z, on every page of the Control window. It warns and never blocks anything.
export default function BeamstopReminder({ status, staff, navigate }) {
  const check = status?.beamstop_check, [notice, setNotice] = useState('');
  if (!check) return null;
  function look() {
    sessionStorage.setItem('smi.setup.focus', String(STEP));
    window.dispatchEvent(new Event('smi:setup-focus'));
    navigate('Beam setup');
  }
  async function fine() {
    if (!window.confirm(`Is the beamstop right for the SAXS detector at ${check.now} mm?\n\nThe reminder stops for this distance, for everybody, and the record keeps who said so and when.`)) return;
    try {
      await request('setup', undefined, 'POST', { action: 'beamstop_fine' });
      setNotice('');
    } catch (err) {
      setNotice(err.message);
    }
  }
  return <div className="beamstop-reminder" role="alert">
    <span>{check.text}</span>
    {staff && <>
      <button className="primary" onClick={look}>Check the beamstop</button>
      <button onClick={fine}>It is fine here</button></>}
    {notice && <em>{notice}</em>}
  </div>;
}
