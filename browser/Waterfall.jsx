import React, { useState } from 'react';
import { ErrorText, Plot, Select, useData } from './ui';

const CURVES = 16;

// The curves of a scan against one thing it varied, as an image (q against that thing) and as curves shifted apart.
// A time series shows it by default, open; for energy, temperature, rotation or position it is offered, folded.
export default function Waterfall({ uid, rev }) {
  const [axis, setAxis] = useState(''), [shift, setShift] = useState(0.4);
  const { result, error } = useData('waterfall', { uid, axis }, rev);
  if (/Process the scan first/.test(error || '') || (!result && !error)) return null;
  if (error) return <ErrorText value={error} />;
  const { offered = [], series, x = [], q = [], z = [] } = result;
  if (!offered.length && !series) return null;
  const drawn = Boolean(result.axis);
  const title = result.label ? `${result.label}${result.unit ? ` (${result.unit})` : ''}` : '';
  const every = Math.max(1, Math.ceil(x.length / CURVES));
  const log = z.map((row) => row.map((v) => (v == null || !(v > 0) ? null : Math.log10(v))));
  const curves = z.map((y, i) => ({ y, i })).filter(({ i }) => i % every === 0);
  return <details className="waterfall" open={Boolean(series)}>
    <summary>{series ? `Curves over ${series === 'elapsed' ? 'time' : 'the series'}` : 'Curves against a varied value (waterfall)'}</summary>
    <ErrorText value={error} />
    <div className="actions">
      <Select label="Against" value={result.axis || ''} options={[['', series ? 'the series' : 'choose…'], ...offered.map((a) => [a.name, a.label])]} set={setAxis} />
      {drawn && <label>Shift curves apart <input type="range" min="0" max="1.2" step=".1" value={shift} onChange={(e) => setShift(+e.target.value)} /></label>}
      {result.note && <small>{result.note}; the other angles are in the single-image curves.</small>}
    </div>
    {drawn && <>
      <Plot traces={[{ type: 'heatmap', x: q, y: x, z: log, colorscale: 'Viridis', colorbar: { title: { text: 'log₁₀ I' } }, hovertemplate: 'q %{x:.3g}, ' + (result.unit || 'value') + ' %{y:.4g}<extra></extra>' }]}
        layout={{ height: 360, xaxis: { type: 'log', title: { text: 'q (nm⁻¹)' } }, yaxis: { title: { text: title } } }} />
      <Plot traces={curves.map(({ y, i }, k) => ({ x: q, y: y.map((v) => (v == null ? null : v * 10 ** (shift * k))), type: 'scatter', mode: 'lines',
        name: `${+x[i].toPrecision(5)}${result.unit ? ' ' + result.unit : ''}`, line: { width: 1.5, color: `hsl(${240 - (240 * k) / Math.max(1, curves.length - 1)}, 75%, 42%)` } }))}
        layout={{ height: 440, showlegend: true, legend: { title: { text: title } }, xaxis: { type: 'log', title: { text: 'q (nm⁻¹)' } },
          yaxis: { type: 'log', title: { text: `Intensity (${result.intensity || 'arbitrary units'}, shifted)` } } }} />
      <small>{x.length} images{every > 1 ? `, every ${every}th as a curve` : ''}.</small>
    </>}
  </details>;
}
