import React, { useState } from 'react';
import { request } from './ui';
import { known } from './scans';
import { parseNumbers, writeNumbers } from './scanNumbers';

const MAX = 32, KEY = 'smi.comparisons';
const stored = () => { try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch { return {}; } };
const rowOf = (uid) => ({ uid, ...known.get(uid) });

// Select scans by their numbers, and keep named selections on this computer.
export default function SelectionTools({ uids, select, locked }) {
  const [text, setText] = useState(''), [note, setNote] = useState(''), [busy, setBusy] = useState(false);
  const [name, setName] = useState(''), [saved, setSaved] = useState(stored), [open, setOpen] = useState('');
  async function find() {
    const { numbers, bad } = parseNumbers(text), used = numbers.slice(0, MAX), notes = [];
    if (bad.length) notes.push(`Not understood: ${bad.join(', ')}.`);
    if (numbers.length > MAX) notes.push(`At most ${MAX} scans can be selected: the first ${MAX} numbers were used.`);
    if (!used.length) return setNote(notes.join(' ') || 'Type or paste some scan numbers first.');
    setBusy(true);
    setNote('');
    try {
      const rows = await request('find-scans', { numbers: used }), byNumber = new Map();
      for (const row of rows) byNumber.set(row.scan_id, [...(byNumber.get(row.scan_id) || []), row]);
      const found = used.filter((n) => byNumber.has(n)), missing = used.filter((n) => !byNumber.has(n));
      const several = found.filter((n) => byNumber.get(n).length > 1);
      found.forEach((n) => known.set(byNumber.get(n)[0].uid, byNumber.get(n)[0]));
      if (found.length) select(found.map((n) => byNumber.get(n)[0].uid));
      notes.unshift(found.length ? `Selected ${found.length} scan${found.length > 1 ? 's' : ''}.` : 'None of these scans was found.');
      if (missing.length) notes.push(`Not found, or not yours to read: ${writeNumbers(missing)}.`);
      if (several.length) notes.push(`Several scans have the number ${writeNumbers(several)}: the newest was taken.`);
      setNote(notes.join(' '));
    } catch (e) {
      setNote(e.message);
    } finally {
      setBusy(false);
    }
  }
  function save() {
    const label = name.trim();
    if (!label || !uids.length || (saved[label] && !window.confirm(`Replace the comparison "${label}"?`))) return;
    const next = { ...saved, [label]: uids.map(rowOf) };
    localStorage.setItem(KEY, JSON.stringify(next));
    setSaved(next);
    setOpen(label);
    setNote(`Saved "${label}" on this computer.`);
  }
  function load() {
    const rows = saved[open] || [];
    rows.forEach((row) => known.set(row.uid, row));
    select(rows.map((row) => row.uid));
    setNote(`Opened "${open}": ${rows.length} scan${rows.length === 1 ? '' : 's'}.`);
  }
  function remove() {
    if (!window.confirm(`Delete the comparison "${open}"? The scans stay as they are.`)) return;
    const { [open]: _, ...next } = saved;
    localStorage.setItem(KEY, JSON.stringify(next));
    setSaved(next);
    setOpen('');
  }
  const names = Object.keys(saved).sort();
  return <details className="selection-tools">
    <summary>Scan numbers and saved comparisons</summary>
    <label>Select by scan number
      <textarea rows="2" placeholder="1146050-1146058, 1146060" value={text} disabled={locked} onChange={(e) => setText(e.target.value)} />
    </label>
    <small>Numbers separated by spaces or commas, and ranges such as 1146050-1146058. They replace the selection.</small>
    <button disabled={locked || busy || !text.trim()} onClick={find}>{busy ? 'Finding…' : 'Select these scans'}</button>
    <label>Save the selection as <input value={name} placeholder="Name" onChange={(e) => setName(e.target.value)} /></label>
    <button disabled={locked || !uids.length || !name.trim()} onClick={save}>Save comparison</button>
    <label>Saved on this computer <select value={open} onChange={(e) => setOpen(e.target.value)}>
      <option value="">{names.length ? 'Choose one…' : 'None yet'}</option>{names.map((n) => <option key={n}>{n}</option>)}</select></label>
    <button disabled={locked || !open} onClick={load}>Open comparison</button>
    <button disabled={!open} onClick={remove}>Delete comparison…</button>
    {note && <small role="status">{note}</small>}
  </details>;
}
