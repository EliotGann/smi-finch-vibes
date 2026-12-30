import React, { useState } from 'react';
import { AXIS_HELP } from './words';

const UNITS = { um: 'µm', deg: '°' };
const HELP = { waxs: 'Where the wide-angle detector is.', energy: 'The energy of the X-rays.', attenuation: 'How much foils weaken the beam.' };

function Target({ label, value, unit, digits, blocked, submit, help }) {
  const [text, setText] = useState('');
  // 1,5 and 500 µm are what people type.
  const typed = text.trim().replace(',', '.').replace(/\s*(um|µm|μm|mm|ev|deg|°|×|x)$/i, '');
  const amount = Number(typed), valid = typed !== '' && Number.isFinite(amount);
  return <form className="target" onSubmit={e => {
    e.preventDefault();
    if (valid && !blocked && submit(amount)) setText('');
  }}>
    <strong title={help}>{label}</strong>
    <output>{Number.isFinite(value) ? value.toFixed(digits) : '—'} {unit}</output>
    <input type="text" inputMode="decimal" value={text} placeholder="Go to" aria-invalid={text.trim() !== '' && !valid} aria-label={`${label} target (${unit})`}
      onChange={e => setText(e.target.value)} />
    <button disabled={blocked || !valid} aria-label={`Move ${label}`}>Go</button>
    {text.trim() !== '' && !valid && <small role="status">Enter a number in {unit}.</small>}
  </form>;
}

export function AxisTargets({ stack, jogs = [], pose = {}, allowed, move }) {
  const axes = jogs.filter(({ device }) => device.startsWith('stage_') === (stack === 'huber'));
  return <section className="targets" aria-label={`${stack} positions`}>
    <h3>{stack === 'huber' ? 'Coarse stage (Huber)' : 'Fine stage (piezo)'} positions</h3>
    {axes.map(({ device, units }) => {
      const key = device.replace(/^sample_/, ''), unit = UNITS[units] || units;
      const name = device.replace(/^(sample_piezo_|stage_)/, '').toUpperCase();
      return <Target key={device} label={name} help={AXIS_HELP[name.toLowerCase()]} value={pose[key]} unit={unit} digits={units === 'um' ? 1 : 3}
        blocked={!Number.isFinite(pose[key]) || !allowed(stack === 'huber' ? 'mvr' : 'mv', device)}
        submit={value => {
          if (!window.confirm(`Move the ${stack === 'huber' ? 'coarse stage (Huber)' : 'fine stage (piezo)'} ${name} from ${pose[key]} to ${value} ${unit}?`)) return false;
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
    {rows.map(([device, label, value, unit, digits, note]) => <Target key={device} {...{ label, value, unit, digits }} help={`${HELP[device]} ${note}`}
      blocked={!setpoints.includes(device) || !allowed('mv', device)}
      submit={target => {
        if (device === 'energy' && Number.isFinite(value) && (target > 4000) !== (value > 4000)) {
          window.alert('Energy cannot cross 4 keV from here: the mirrors must change too. Ask beamline staff.');
          return false;
        }
        if (device === 'attenuation' && target < 1) {
          window.alert('Attenuation is 1 (no foils) or more.');
          return false;
        }
        if (!window.confirm(`Change ${label} to ${target} ${unit} now?\n${note}`)) return false;
        move('setpoint', target, device);
        return true;
      }} />)}
    <small>Energy stays on one side of 4 keV. Ask staff to cross it.</small>
  </section>;
}
