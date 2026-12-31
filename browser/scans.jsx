import React from 'react';
import { NAMES } from './columns';
import { writeNumbers } from './scanNumbers';

// Names often keep the template of the file name, as in AGB_{energy_energy:.2f}eV_wa{waxs_arc:04.1f}_sdd{pil2M_motor_z:.1f}mm.
export function plainName(name) {
  const text = String(name ?? '');
  const plain = text.replace(/[A-Za-z]*\{[^}]*\}[A-Za-z°%]*/g, '').replace(/[_\s-]{2,}/g, '_').replace(/^[_\s-]+|[_\s-]+$/g, '');
  return plain || (text.startsWith('{') ? 'no name' : text || 'no name');
}

// Every scan a list or a page has shown, so that its name can be used instead of its unique ID.
export const known = new Map();
export function scanLabel(uid) {
  const row = known.get(uid);
  return row?.scan_id != null ? `#${row.scan_id} ${plainName(row.sample_name)}` : String(uid).slice(0, 8);
}

// The backgrounds connected to scans, for the whole window: scan to {reference, factor, ...}, background to its scans.
export const links = new Map(), backgrounds = new Map();
export function setLinks(found) {
  links.clear();
  backgrounds.clear();
  Object.entries(found?.links || {}).forEach(([uid, link]) => links.set(uid, link));
  Object.entries(found?.backgrounds || {}).forEach(([uid, list]) => backgrounds.set(uid, list));
}
// What a list or a chip adds to a scan that is, or has, a background.
export function linkText(uid) {
  const link = links.get(uid);
  return link ? `background: ${link.reference_name || link.reference.slice(0, 8)}` : backgrounds.has(uid) ? 'is a background' : '';
}

export function fieldName(field) {
  const detector = Object.keys(NAMES).find((d) => field?.startsWith(d));
  return detector ? `${NAMES[detector]} (${field.replace(/_image$/, '')})` : field?.startsWith('OAV') ? `Sample camera (${field.replace(/_image$/, '')})` : field;
}

// The detectors by what they measure; other recorded signals only matter when there is neither.
export function measured(detectors) {
  const list = String(detectors || '').split(', ').filter((d) => d && d !== '?');
  const known = list.filter((d) => NAMES[d]).map((d) => NAMES[d]);
  return known.length ? known.join(' + ') : list[0]?.startsWith('OAV') ? 'sample camera' : list[0] || '';
}

const thisYear = String(new Date().getFullYear());
export function when(time) {
  const [, year, month, day, clock] = String(time || '').match(/^(\d{4})-(\d\d)-(\d\d) (\d\d:\d\d)/) || [];
  if (!year) return '';
  const name = new Date(+year, +month - 1, +day).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
  return `${name}${year === thisYear ? '' : ` ${year}`}, ${clock}`;
}

export function size(row) {
  const n = row.n_steps;
  if (!row.exit_status || row.exit_status === '?') return 'not finished';
  return n === 1 ? '1 point' : Number.isFinite(n) ? `${n} points` : 'no data';
}

// The end of a long name often tells two scans apart, so the middle goes.
export const shortName = (name) => (name.length > 36 ? `${name.slice(0, 20)}…${name.slice(-14)}` : name);

export function ScanRow({ row, ...button }) {
  const failed = !['success', '?', undefined, 'no-run'].includes(row.exit_status);
  return <button className="scan" title={[`#${row.scan_id}`, row.sample_name, row.plan_name, row.exit_status, row.data_session, row.detectors, row.time, row.uid].filter(Boolean).join('\n')} {...button}>
    <span className="scan-name">{shortName(plainName(row.sample_name))}</span>
    <b>#{row.scan_id}</b>
    <small>{[when(row.time), row.plan_name, measured(row.detectors)].filter(Boolean).join(' · ')}</small>
    <small className={failed ? 'failed' : ''}>{failed ? `${row.exit_status === 'abort' ? 'stopped' : 'failed'}, ` : ''}{size(row)}{linkText(row.uid) && <i className="background-tag"> · {linkText(row.uid)}</i>}</small>
  </button>;
}

const day = (offset) => { const d = new Date(); d.setHours(0, 0, 0, 0); d.setDate(d.getDate() + offset); return d.getTime() / 1000; };
// The day of the newest scan seen, since on most days there is none.
function newestDay() {
  const last = [...known.values()].map((r) => r.time).filter(Boolean).sort().at(-1), at = last ? new Date(`${last.slice(0, 10)}T00:00`) : new Date(day(0) * 1000);
  const next = new Date(at);
  next.setDate(next.getDate() + 1);
  return [at / 1000, next / 1000];
}
const PERIODS = { today: () => [day(0)], yesterday: () => [day(-1), day(0)], 'last 7 days': () => [day(-6)], 'last 30 days': () => [day(-29)] };

// Detector and date. Each choice is an ordinary search filter, so it shows and is removed with the others.
export function QuickFilters({ filters, change }) {
  const detector = filters.find((f) => f[1] === 'detectors')?.[2] || '';
  const since = filters.find((f) => f[0] === 'since')?.[2], before = filters.find((f) => f[0] === 'before')?.[2];
  const period = Object.keys(PERIODS).find((p) => String(PERIODS[p]()) === String([since, before].filter(Boolean)));
  const others = (key) => filters.filter((f) => f[1] !== key);
  const span = ([from, to]) => change([...others('time'), ['since', 'time', String(from)], ...(to ? [['before', 'time', String(to)]] : [])]);
  return <div className="quick-filters">
    <label>Detector <select value={detector} onChange={(e) => change([...others('detectors'), ...(e.target.value ? [['contains', 'detectors', e.target.value]] : [])])}>
      <option value="">Any</option><option value="pil2M">SAXS</option><option value="pil900KW">WAXS</option><option value="OAV_writing">Sample camera</option></select></label>
    <label>Taken <select value={since ? period || 'day' : ''} onChange={(e) => (e.target.value === 'day' ? span(newestDay()) : e.target.value ? span(PERIODS[e.target.value]()) : change(others('time')))}>
      <option value="">Any day</option>{Object.keys(PERIODS).map((p) => <option key={p}>{p}</option>)}<option value="day">on one day…</option></select></label>
    {since && !period && <input type="date" aria-label="Day" defaultValue={new Date(since * 1000).toLocaleDateString('en-CA')} onChange={(e) => {
      if (!(e.target.value >= '2015')) return; // still being typed
      const start = new Date(`${e.target.value}T00:00`), end = new Date(start);
      end.setDate(end.getDate() + 1);
      span([start / 1000, end / 1000]);
    }} />}
  </div>;
}

export function filterText([type, key, value]) {
  if (type === 'since') return `from ${new Date(value * 1000).toLocaleDateString()}`;
  if (type === 'before') return `before ${new Date(value * 1000).toLocaleDateString()}`;
  if (type === 'scan') return `scan #${value}`;
  if (type === 'like') return `${key === 'sample_name' ? 'name with' : key}: ${value.replace(/^%|%$/g, '')}`;
  if (key === 'detectors') return NAMES[value] || (value === 'OAV_writing' ? 'sample camera' : value);
  return `${{ anywhere: 'text', data_session: 'proposal', project_name: 'project', cycle: 'cycle' }[type === 'anywhere' ? type : key] || key}: ${value}`;
}

// What is selected, whatever the list shows now: scans of two searches or cycles can be compared.
export function SelectedScans({ uids, known, select, children }) {
  const [copied, setCopied] = React.useState('');
  return <div className="selected-scans" aria-label="Selected scans">
    {uids.length > 3 && <b>{uids.length} scans</b>}
    {uids.length > 1 && <button onClick={() => select([])}>Unselect all</button>}
    <button title="Copy the numbers of the selected scans, to send to a colleague or paste into the scan numbers box" onClick={() => {
      const text = writeNumbers(uids.map((u) => known.get(u)?.scan_id).filter(Number.isFinite));
      navigator.clipboard?.writeText(text).then(() => setCopied(`Copied: ${text}`), () => setCopied(text));
    }}>Copy scan numbers</button>
    {copied && <small role="status">{copied}</small>}
    {uids.map((uid) => {
      const row = known.get(uid);
      return <span key={uid} title={[uid, linkText(uid)].filter(Boolean).join('\n')}>{row?.scan_id != null ? <><b>#{row.scan_id}</b> {plainName(row.sample_name)}</> : uid.slice(0, 8)}
        {linkText(uid) && <small className="background-tag"> · {linkText(uid)}</small>}
        <button aria-label={`Unselect ${row?.scan_id ?? uid}`} onClick={() => select(uids.filter((u) => u !== uid))}>×</button></span>;
    })}
    {children}
  </div>;
}
