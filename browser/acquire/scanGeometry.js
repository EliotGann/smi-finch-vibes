function shift([[a, b], [c, d]], degrees, dx, dy) {
  const angle = (degrees * Math.PI) / 180;
  const u = Math.cos(angle) * dx - Math.sin(angle) * dy,
    v = Math.sin(angle) * dx + Math.cos(angle) * dy;
  return [a * u + b * v, c * u + d * v];
}
const usable = (m) => m && Number.isFinite(m[0][0] * m[1][1] - m[0][1] * m[1][0]) && m[0][0] * m[1][1] !== m[0][1] * m[1][0];
const finite = (...values) => values.every(Number.isFinite);

// Inverse of camera.click_delta: a target is at the beam when the piezo reaches its XY. A saved sample
// also knows where the Huber was, so its mark stays on it when the Huber moves.
export function project(scope, target, huber) {
  if (!usable(scope?.matrix) || !scope.center || !target || !finite(...scope.center)) return null;
  const { piezo_x, piezo_y, piezo_chi, stage_chi } = scope.pose;
  if (!finite(piezo_x, piezo_y, piezo_chi, stage_chi, ...target)) return null;
  const [x, y] = shift(scope.matrix, piezo_chi + stage_chi, piezo_x - target[0], piezo_y - target[1]);
  const { stage_x, stage_y } = scope.pose;
  const [hx, hy] = scope.huber_matrix && finite(stage_x, stage_y, ...(huber || [NaN]))
    ? shift(scope.huber_matrix, stage_chi, stage_x - huber[0], stage_y - huber[1]) : [0, 0];
  return [scope.center[0] + x + hx, scope.center[1] + y + hy];
}

// The same from above, in X and Z, with the calibration made with that camera (top_calibration.click_offset).
export function projectTop(top, center, now, pose) {
  const { piezo, huber } = top?.calibrated || {};
  if (!usable(piezo?.matrix) || !center || !finite(now?.piezo_x, now?.piezo_z, pose.piezo_x, pose.piezo_z)) return null;
  if (piezo.turn != null && !(Math.abs(top.turn - piezo.turn) <= 1)) return null; // turned since the calibration
  const [x, y] = shift(piezo.matrix, 0, now.piezo_x - pose.piezo_x, now.piezo_z - pose.piezo_z);
  const [hx, hy] = usable(huber?.matrix) && finite(now.stage_x, now.stage_z, pose.stage_x, pose.stage_z)
    ? shift(huber.matrix, 0, now.stage_x - pose.stage_x, now.stage_z - pose.stage_z) : [0, 0];
  return [center[0] + x + hx, center[1] + y + hy];
}

// How far a sample is from the present position along the axis the picture does not show, in µm. The Huber counts too.
export function depth(now, pose, axis) {
  const piezo = pose[`piezo_${axis}`] - now?.[`piezo_${axis}`], huber = (pose[`stage_${axis}`] - now?.[`stage_${axis}`]) * 1000;
  return Number.isFinite(piezo) ? piezo + (Number.isFinite(huber) ? huber : 0) : null;
}

// Where a quick scan goes, for drawing. The server makes the plan.
export function footprint({ kind, width, height, nx, ny }, center) {
  if (kind === 'image' || !center || !finite(...center, width, height, nx, ny)) return null;
  const hx = kind === 'line_y' ? 0 : width / 2, hy = kind === 'grid' ? height / 2 : kind === 'line_y' ? width / 2 : 0;
  return { x0: center[0] - hx, x1: center[0] + hx, y0: center[1] - hy, y1: center[1] + hy,
    cols: kind === 'line_y' ? 1 : nx, rows: kind === 'grid' ? ny : kind === 'line_y' ? nx : 1 };
}
