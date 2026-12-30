// Which scans are measurements, and which only set up the experiment. Read from the start document alone, so a guess:
// real data of the allowed proposals show where it is sure (a name nobody typed, a motor that only alignment moves)
// and where it is not (a long line scan of the sample position, which may be either).
const SAMPLE_MOTORS = /^piezo_[xyz]$/;
const SETUP_PLANS = /calibrat|_test$|^motor_cycle|^attenuator_ab/;
const LINE_PLANS = /^(rel_)?scan$/;

// The name that is left when the file name template and its leftovers are taken away: test_test and snapshot are what the
// beamline writes when nobody gave the sample a name.
export function unnamed(name) {
  const plain = String(name ?? '').replace(/_?\{[^}]*\}/g, '').replace(/(?:ev)?(?:_wa)?(?:_?sdd)?(?:mm)?$/i, '').replace(/^_+|_+$/g, '').toLowerCase();
  return !plain || /^(test_test|test|snapshot|unnamed)$/.test(plain);
}

// 'measurement', 'alignment' (a scan of a motor to find a position, or a calibration) or 'test' (a single image of nothing in particular).
export function kindOf(row) {
  const plan = row.plan_name || '', motors = row.motors || [], points = Number(row.num_points) || 0;
  const detectors = String(row.detectors || '').split(', ').filter((d) => d && d !== '?');
  if (SETUP_PLANS.test(plan)) return 'alignment';
  if (LINE_PLANS.test(plan)) {
    if (motors.some((m) => !SAMPLE_MOTORS.test(m)) || points > 5 || unnamed(row.sample_name)) return 'alignment';
    return 'measurement';
  }
  if (plan === 'count') {
    if (detectors.length && !detectors.some((d) => /^pil(2M|900KW)$/.test(d))) return 'test';
    return unnamed(row.sample_name) ? 'test' : 'measurement';
  }
  return 'measurement';
}

export const hiddenByFilter = (rows) => rows.filter((row) => kindOf(row) !== 'measurement');
