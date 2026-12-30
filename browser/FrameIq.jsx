import React, { useEffect, useState } from 'react';
import { ErrorText, Plot, useData } from './ui';

// I(q) of the picture on screen, once the scan has been processed, so that picture and curve are seen together.
export default function FrameIq({ uid, index, rev, onGeometry, energy }) {
  const [asked, setAsked] = useState(index);
  useEffect(() => {
    const timer = setTimeout(() => setAsked(index), 250);
    return () => clearTimeout(timer);
  }, [index]);
  const { result, error } = useData('frame-iq', { uid, index: asked }, rev);
  useEffect(() => { onGeometry?.(result?.geometry); }, [result]);
  if (/Process the scan first/.test(error)) return <p><small>Its I(q) appears here once the scan is processed: Process data, then Process primary scan.</small></p>;
  if (error) return <ErrorText value={error} />;
  if (!result) return <p><small>Reading I(q) of this image…</small></p>;
  return <Plot
    traces={[{ x: result.q, y: result.intensity, type: 'scatter', mode: 'lines', line: { width: 1.6 } }]}
    layout={{ height: 360, title: { text: `I(q) of image ${result.index + 1} of ${result.total}${Number.isFinite(energy) && result.index === index ? `, ${energy.toFixed(1)} eV` : ''}`, font: { size: 14 } }, xaxis: { type: 'log', title: { text: 'q (nm⁻¹)' } },
      yaxis: { type: 'log', title: { text: `Intensity (${result.unit || 'arbitrary units'})` } } }} />;
}
