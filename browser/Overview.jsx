import React, { useEffect, useMemo, useState } from 'react';
import { ErrorText, request } from './ui';
import { known, when } from './scans';
import { sortRows, summarize } from './sampleTable';
import Thumbs from './Thumbs';

const HINTS = { stopped: 'Ended early by someone. What was measured until then is kept', failed: 'Ended by an error', unfinished: 'Still running, or the end was never recorded', measurements: 'Scans that are not alignment or tests, as far as can be told' };
const PAGE = 300, MOST = 20;
const COLUMNS = [['name', 'Sample'], ['scans', 'Scans'], ['measurements', 'Measured'], ['saxs', 'SAXS'], ['waxs', 'WAXS'], ['last', 'Last taken'], ['ok', 'Succeeded'], ['stopped', 'Stopped'], ['failed', 'Failed'], ['unfinished', 'No end'], ['energy', 'Energy']];

// One row for each sample of the chosen proposal, from the catalog search in big pages: no run is opened.
export default function Overview({ filters, only, setOnly, open, rev }) {
  const [rows, setRows] = useState([]), [done, setDone] = useState(false), [error, setError] = useState('');
  const [sort, setSort] = useState('last'), [descending, setDescending] = useState(true), [pictures, setPictures] = useState('');
  const proposal = filters.some((f) => f[1] === 'data_session'), key = JSON.stringify(filters);
  useEffect(() => {
    setRows([]);
    setDone(false);
    setError('');
    if (!proposal) return;
    const stop = new AbortController();
    (async () => {
      try {
        for (let page = 0; page < MOST; page++) {
          const got = await request('search', { filters, page, size: PAGE }, stop.signal);
          got.rows.forEach((row) => known.set(row.uid, row));
          setRows((before) => [...before, ...got.rows]);
          if (!got.more) return setDone(true);
        }
        setDone(true);
      } catch (e) {
        if (!stop.signal.aborted) setError(e.message);
      }
    })();
    return () => stop.abort();
  }, [key, rev]);
  const samples = useMemo(() => sortRows(summarize(rows, only), sort, descending), [rows, only, sort, descending]);
  if (!proposal) return <p>Choose a proposal in the scans panel to see its samples.</p>;
  const hide = (name) => (name === sort ? (descending ? ' ▼' : ' ▲') : '');
  return <section className="overview" aria-label="Samples of the proposal">
    <p role="status" className={done || error ? '' : 'working'}>
      {rows.length} scans read{done ? '' : '…'}{done && rows.length >= PAGE * MOST ? ` (the newest ${PAGE * MOST} only)` : ''}. {samples.length} samples.
      Click a sample to see its newest scans in Explore.
    </p>
    <ErrorText value={error} />
    <label><input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} /> Only measurements, leave out alignment and test shots</label>
    <div className="baseline-table">
      <table>
        <thead><tr>{COLUMNS.map(([name, text]) => <th key={name} aria-sort={name === sort ? (descending ? 'descending' : 'ascending') : undefined}>
          <button title={HINTS[name]} onClick={() => { setDescending(name === sort ? !descending : name !== 'name'); setSort(name); }}>{text}{hide(name)}</button></th>)}<th>Pictures</th></tr></thead>
        <tbody>{samples.map((s) => <React.Fragment key={s.name}><tr>
          <td><button title={`${s.name}\nShow ${Math.min(32, s.uids.length)} of its ${s.scans} scans`} onClick={() => open(s.uids.slice(0, 32), s)}>{s.name}</button></td>
          <td>{s.scans}</td><td>{s.measurements}</td><td>{s.saxs}</td><td>{s.waxs}</td><td>{when(s.last)}</td><td>{s.ok}</td><td>{s.stopped || ''}</td>
          <td className={s.failed ? 'failed' : ''}>{s.failed || ''}</td><td>{s.unfinished || ''}</td><td className="energy">{s.energy}</td>
          <td><button className="pictures" aria-pressed={pictures === s.name} title="Small pictures of its newest scans" onClick={() => setPictures(pictures === s.name ? '' : s.name)}>Pictures</button></td></tr>
          {pictures === s.name && <tr className="sample-pictures"><td colSpan={COLUMNS.length + 1}><small>First image of its newest {Math.min(24, s.uids.length)} scans</small>
            <Thumbs uids={s.uids.slice(0, 24)} open={open} /></td></tr>}</React.Fragment>)}</tbody>
      </table>
    </div>
  </section>;
}
