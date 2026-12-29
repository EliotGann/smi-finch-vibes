import React, { useState } from 'react';

const UNITS = { um: 'µm', deg: '°' };

function Target({ label, value, unit, digits, blocked, submit }) {
  const [text, setText] = useState('');
  const amount = Number(text);
  const valid = text.trim() !== '' && Number.isFinite(amount);
  return <form className="target" onSubmit={e => {
    e.preventDefault();
    if (valid && !blocked && submit(amount)) setText('');
  }}>
    <strong>{label}</strong>
    <output>{Number.isFinite(value) ? value.toFixed(digits) : '—'} {unit}</output>
    <input type="number" step="any" value={text} placeholder="Go to" aria-label={`${label} target (${unit})`}
      onChange={e => setText(e.target.value)} />
    <button disabled={blocked || !valid} aria-label={`Move ${label}`}>Go</button>
  </form>;
}

export function AxisTargets({ stack, jogs = [], pose = {}, allowed, move }) {
  const axes = jogs.filter(({ device }) => device.startsWith('stage_') === (stack === 'huber'));
  return <section className="targets" aria-label={`${stack} positions`}>
    <h3>{stack === 'huber' ? 'Huber' : 'Piezo'} positions</h3>
    {axes.map(({ device, units }) => {
      const key = device.replace(/^sample_/, ''), unit = UNITS[units] || units;
      const name = device.replace(/^(sample_piezo_|stage_)/, '').toUpperCase();
      return <Target key={device} label={name} value={pose[key]} unit={unit} digits={units === 'um' ? 1 : 3}
        blocked={!Number.isFinite(pose[key]) || !allowed(stack === 'huber' ? 'mvr' : 'mv', device)}
        submit={value => {
          if (!window.confirm(`Move ${stack} ${name} from ${pose[key]} to ${value} ${unit}?`)) return false;
          move('position', value, device);
          return true;
        }} />;
    })}
    <small>Any position within the motor’s limits.</small>
  </section>;
}

export function BeamlineTargets({ status, setpoints = [], allowed, move }) {
  const rows = [
    ['waxs', 'WAXS arc', status?.waxs_arc, '°', 2, 'The beamstop moves with it.'],
    ['energy', 'Energy', status?.energy, 'eV', 1, 'The beam moves while the energy changes.'],
    ['attenuation', 'Attenuation', status?.attenuation, '×', 1, '1 takes all foils out.'],
  ];
  return <section className="targets" aria-label="Beamline settings">
    <h3>Beamline</h3>
    {rows.map(([device, label, value, unit, digits, note]) => <Target key={device} {...{ label, value, unit, digits }}
      blocked={!setpoints.includes(device) || !allowed('mv', device)}
      submit={target => {
        if (!window.confirm(`Change ${label} to ${target} ${unit} now?\n${note}`)) return false;
        move('setpoint', target, device);
        return true;
      }} />)}
    <small>Energy stays on one side of 4 keV. Ask staff to cross it.</small>
  </section>;
}
