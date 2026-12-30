// The place under the pointer in the units of the current (possibly zoomed) linear axes.
export function mapPointer(event, element = event.currentTarget) {
  const plot = element.querySelector('.js-plotly-plot');
  const rect = plot?.querySelector('.nsewdrag')?.getBoundingClientRect();
  const layout = plot?._fullLayout;
  if (!rect || !layout) return null;
  const x = event.clientX - rect.left,
    y = event.clientY - rect.top;
  return {
    inside: x >= 0 && y >= 0 && x <= rect.width && y <= rect.height,
    x: layout.xaxis.p2d(Math.min(rect.width, Math.max(0, x))),
    y: layout.yaxis.p2d(Math.min(rect.height, Math.max(0, y))),
  };
}
