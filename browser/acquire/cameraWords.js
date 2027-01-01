// What the box of a camera picture says when the picture cannot be had. A message about coordinates (a box whose two corners are the wrong way round,
// such as "x1 must be greater than or equal to x0") is a fault of the box, not something to read out: say what it means and what to do.
export function pictureError(text, camera = 'top-down') {
  if (/\b[xy][01]\b|must be (greater|less|at least|at most)/i.test(text || '')) {
    return `The ${camera} box is empty or upside down after turning the bar. Draw it again.`;
  }
  return text || '';
}
