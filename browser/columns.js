// Recorded signals and scan axes, in words.
export const NAMES = { pil2M: 'SAXS', pil900KW: 'WAXS' };
const AXES = { x: 'X', y: 'Y', z: 'Z' };
const OWN = {
  frame: 'Image number', seq_num: 'Point number', time: 'Time', energy_energy: 'Energy (eV)', energy_energy_setpoint: 'Energy asked for (eV)',
  energy_bragg: 'Monochromator angle', energy_ivugap: 'Undulator gap', energy_harmonic: 'Undulator harmonic', waxs_arc: 'WAXS arc angle',
  waxs_bsx: 'WAXS beamstop X', waxs_bsy: 'WAXS beamstop Y',
  energy_set: 'Energy asked for (eV)', incident_angle: 'Incidence angle (°)', stage_phi: 'Sample rotation (Coarse stage φ)',
  x: 'Position X, from the centre', y: 'Position Y, from the centre', elapsed: 'Elapsed time (s)', image_number: 'Image count',
  linkam_temperature: 'Temperature (Heating stage)', linkam_temperature_current: 'Temperature (Heating stage)',
};
// A recorded signal in words; names that are not known stay as they are.
export function columnName(key) {
  if (OWN[key]) return OWN[key];
  const asked = key.match(/^(.+?)_(?:user_)?setpoint$/);
  if (asked) {
    const base = columnName(asked[1]);
    return base === asked[1] ? key : `${base}, asked for`;
  }
  const detector = key.match(/^(pil2M|pil900KW)_(.+)$/);
  if (detector) {
    const [, d, rest] = detector, name = NAMES[d], total = rest.match(/^stats(\d)_total(_corrected)?$/), motor = rest.match(/^motor_([xyz])$/);
    if (total) return `${name} ${total[1] === '1' ? 'total counts' : `counts in region ${total[1]}`}${total[2] ? ' (corrected)' : ''}`;
    if (motor) return `${name} ${motor[1] === 'z' ? 'distance (Z)' : `position ${AXES[motor[1]]}`}`;
    if (rest === 'cam_file_number') return `${name} file number`;
    return key;
  }
  const piezo = key.match(/^piezo_([xyz])$/);
  return piezo ? `Fine stage ${AXES[piezo[1]]}` : key;
}

// What to plot first: the scanned motor against the total of a detector. A map for two motors.
export function defaultAxes(columns, start) {
  const numeric = (k) => columns[k]?.some((v) => typeof v === 'number');
  const scanned = (start?.hints?.dimensions || []).map(([fields]) => fields?.[0]).filter(numeric);
  const total = ['pil2M', 'pil900KW'].map((d) => `${d}_stats1_total`).concat(Object.keys(columns).filter((k) => /_stats1_total$/.test(k))).find(numeric);
  const x = scanned[0] || (numeric('frame') ? 'frame' : Object.keys(columns).find(numeric));
  return scanned.length > 1 && total ? { x, y: scanned[1], z: total } : { x, y: total || '', z: '' };
}
