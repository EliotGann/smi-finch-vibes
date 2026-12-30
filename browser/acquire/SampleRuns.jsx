import React from 'react';
import { useData } from '../ui';
import { openRun } from '../windows';

export default function SampleRuns({ sample }) {
  const byId = useData('search', { filters: [['exact', 'sample_id', sample.id]], page: 0 });
  const none = byId.result?.rows.length === 0;
  const byName = useData(none ? 'search' : null, { filters: [['exact', 'sample_name', sample.name]], page: 0 });
  const found = none ? byName : byId;
  const rows = found.result?.rows || [];
  return <section className="sample-runs" aria-label={`Scans of ${sample.name}`}>
    <h4>Scans of this sample</h4>
    {found.error && <small>To list scans, log in to read data in the Analysis window. {found.error}</small>}
    {!found.error && !found.result && <small>Looking for scans…</small>}
    {found.result && !rows.length && <small>No scans found.</small>}
    {none && rows.length > 0 && <small>Matched by name only, so these may be another sample.</small>}
    <ul>{rows.map(run => <li key={run.uid}>
      <button className="scan" onClick={() => openRun(run.uid)} title="Open in Analysis">
        <b>#{run.scan_id}</b> {run.plan_name} <small>{run.time}</small>
      </button>
    </li>)}</ul>
    {found.result?.total > rows.length && <small>Newest {rows.length} of {found.result.total}.</small>}
  </section>;
}
