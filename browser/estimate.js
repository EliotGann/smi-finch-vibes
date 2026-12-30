// How long a calculation of scans takes: a fixed part for each scan and a time for each image of each detector.
// The first guess comes from scans timed on real data; the last run on this computer replaces it.
const KEY = 'smi.speed', FIXED = 10, GUESS = 0.36;

const detectorsOf = (row) => Math.max(1, String(row?.detectors || '').split(', ').filter((d) => /^pil(2M|900KW)$/.test(d)).length);
export const images = (rows) => rows.reduce((sum, row) => sum + (Number(row?.n_steps) || 1) * detectorsOf(row), 0);

export function perImage() {
  try {
    const found = JSON.parse(localStorage.getItem(KEY))?.perImage;
    return found > 0 ? found : GUESS;
  } catch {
    return GUESS;
  }
}

export const seconds = (rows, each = perImage()) => FIXED * rows.length + each * images(rows);

export function words(s) {
  return s < 100 ? `${Math.max(10, Math.ceil(s / 10) * 10)} s` : s < 5400 ? `${Math.ceil(s / 60)} min` : `${(s / 3600).toFixed(1)} h`;
}

// What a finished run says about the next one, kept unless it is absurd.
export function learn(elapsed, rows) {
  const each = (elapsed - FIXED * rows.length) / images(rows);
  if (!(each >= 0.02 && each <= 10)) return null;
  try {
    localStorage.setItem(KEY, JSON.stringify({ perImage: +each.toFixed(3), at: Date.now() }));
  } catch {}
  return each;
}
