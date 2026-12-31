// The usual order of an experiment: samples in the list, the bar on the stage, vacuum, positions, measure, look at what failed.
// It answers with what is missing first, or null when the page itself shows what to do.
const many = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

export function nextStep({ page, idle, paused, waiting, chamber, samples, bar, listed, placed, unsure, left, problems, photo = 0 }) {
  const to = (text, button, go) => ({ text, button, go }), here = (go) => page === go;
  if (paused) return here('QueueServer') ? null : to('the scan is paused. Continue or stop it in the bar above.');
  if (!idle && chamber !== 'pumping') return null; // something runs
  if (waiting) return to(`${many(waiting, 'scan')} ${waiting === 1 ? 'waits' : 'wait'} in the queue. Press Start above when you are ready.`, ...(here('QueueServer') ? [] : ['Look at the queue', 'QueueServer']));
  if (!samples) return to('put your samples in the list, by hand or from a spreadsheet.', 'Add samples', 'Samples');
  if (!bar) return to('say which bar or holder is on the stage.', 'Choose it', 'Samples');
  if (!listed) return to(`${bar} is on the stage and has no samples yet.`, 'Put samples on it', 'Samples');
  const open = placed < listed ? `${listed - placed} of ${listed} samples on ${bar} have no position` : '';
  if (chamber === 'pumping') return open && !here('Camera') ? to(`the chamber is being pumped. Meanwhile, ${open}.`, 'Place them', 'place') : to('the chamber is being pumped. Scans can start when it is done.');
  if (chamber === 'venting') return to('the chamber is being vented.');
  if (['vented', 'between', 'failed', 'cancelled'].includes(chamber)) {
    const text = chamber === 'vented' ? 'the chamber is vented. When your samples are in and the door is closed, pump it.' : 'the chamber is not ready for scans. Pump it, or ask staff if it does not get there.';
    return here('Environment') ? to(text) : to(text, 'Go to the chamber', 'Environment');
  }
  if (open && photo) return to(`${open}. ${photo === listed - placed ? 'All of them are' : `${many(photo, 'sample')} ${photo === 1 ? 'is' : 'are'}`} marked on the photo of ${bar}: find the bar on the camera next.`, 'Find the bar', 'find');
  if (open) return to(`${open}.`, 'Place them', 'place');
  if (problems && !here('QueueServer')) return to(`${many(problems, 'sample')} to look at again.`, 'Show what went wrong', 'QueueServer');
  if (unsure && left) return to(`nobody has seen ${unsure === 1 ? 'one position' : `${unsure} positions`} on ${bar} yet.`, 'Check on the camera', 'check');
  if (left) return here('Experiment') ? null : to(`${left === listed ? `all ${left}` : `${left} more`} on ${bar} are placed.`, 'Measure them…', 'measure');
  if (problems) return null;
  return to(`all ${listed} on ${bar} are measured. Look at the results, or put the next bar on the stage.`, 'Open Analysis', 'analysis');
}
