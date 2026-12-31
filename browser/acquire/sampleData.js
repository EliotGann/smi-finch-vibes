export const poseOf = (sample) => sample.refined || sample.nominal;

export function hasPosition(sample) {
  const pose = poseOf(sample);
  return pose?.frame === 'lab' && [pose.piezo_x, pose.piezo_y].every(Number.isFinite);
}

// Spreadsheet columns and notes, which go into the metadata of every scan of the sample.
export function details(sample) {
  return { ...sample.md?.columns, ...(sample.md?.notes ? { notes: sample.md.notes } : {}) };
}

export function sampleMd(sample) {
  const found = details(sample);
  return { sample_id: sample.id, holder_id: sample.holder_id, ...(Object.keys(found).length ? { sample_metadata: found } : {}) };
}

export const scanMd = (sample) => ({
  sample_name: sample.name, ...sampleMd(sample), ...(sample.md?.project_name ? { project_name: sample.md.project_name } : {}) });

// A sample of another proposal: its data would go to the active one.
export const elsewhere = (sample, proposal) => (sample?.md?.proposal && sample.md.proposal !== proposal ? sample.md.proposal : null);

// The piezo alone returns to a sample, so a Huber move since then leaves it beside the beam.
export function huberMoved(sample, now) {
  const then = poseOf(sample);
  return ['stage_x', 'stage_y', 'stage_z'].some(
    (k) => Number.isFinite(then?.[k]) && Number.isFinite(now?.[k]) && Math.abs(then[k] - now[k]) > 0.005);
}

export const version = (sample) => ({ sample_id: sample.id, updated: sample.updated });

// The latest that the queue knows about each sample: measured, failed, without beam, running or waiting.
export function fatesOf(state) {
  const found = {}, WORDS = { completed: 'measured', skipped: 'not aligned', failed: 'failed', stopped: 'stopped', aborted: 'stopped' };
  for (const [id, fate] of Object.entries(state?.fates || {})) found[id] = { word: WORDS[fate.outcome] || fate.outcome, at: fate.at, uid: fate.uid, run: fate.run }; // all of the history
  for (const item of [...(state?.history || [])].reverse()) {
    if (item.sample_id && item.data) found[item.sample_id] = { word: item.dark ? 'without beam' : WORDS[item.outcome] || item.outcome, at: item.finished, uid: item.uid, run: item.run_uids?.[0] };
  }
  for (const id of state?.waiting_ids || []) found[id] = { word: 'waiting' }; // all of the queue, not only the first hundred
  for (const item of state?.queue || []) if (item.sample_id && item.data) found[item.sample_id] = { word: 'waiting' };
  if (state?.running_item?.sample_id) found[state.running_item.sample_id] = { word: 'running' };
  return found;
}
