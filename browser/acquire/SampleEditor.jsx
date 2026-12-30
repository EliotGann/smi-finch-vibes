import React, { useState } from 'react';
import { version } from './sampleData';

const when = (seconds) => new Date(seconds * 1000).toLocaleString();
const place = (pose) => pose && ['x', 'y', 'z'].map((a) => pose[`piezo_${a}`]?.toFixed(1) ?? '—').join(', ');

// Keeps the version it was opened with, so a change made elsewhere is reported and not overwritten.
export default function SampleEditor({ sample, edit, close }) {
  const [opened] = useState(sample), { md } = opened;
  const [name, setName] = useState(opened.name), [notes, setNotes] = useState(md.notes || '');
  const [project, setProject] = useState(md.project_name || ''), [priority, setPriority] = useState(md.priority ?? '');
  const [proposal, setProposal] = useState(md.proposal || '');
  const [columns, setColumns] = useState(Object.entries(md.columns || {}));
  const [xyz, setXYZ] = useState(['x', 'y', 'z'].map((a) => opened.nominal?.[`piezo_${a}`] ?? ''));
  const [busy, setBusy] = useState(false), [problem, setProblem] = useState('');
  async function send(spec) {
    setBusy(true);
    setProblem('');
    try {
      await edit({ ...version(opened), ...spec });
      close();
    } catch (err) {
      setProblem(err.message);
      setBusy(false);
    }
  }
  function save(event) {
    event.preventDefault();
    const before = md.columns || {};
    const kept = columns.filter(([k]) => k.trim()).map(([k, v]) => [k.trim(), String(before[k]) === v ? before[k] : v]);
    send({ op: 'edit', name, notes, project, proposal, priority: priority === '' ? null : Number(priority), columns: Object.fromEntries(kept) });
  }
  const change = (i, j, value) => setColumns(columns.map((c, n) => (n === i ? (j ? [c[0], value] : [value, c[1]]) : c)));
  return <form className="sample-editor" aria-label={`Edit ${opened.name}`} onSubmit={save}>
    <label>Name <input value={name} maxLength={128} onChange={(e) => setName(e.target.value)} /></label>
    <label>Details <textarea rows={2} value={notes} maxLength={2000} onChange={(e) => setNotes(e.target.value)} /></label>
    <label>Project <input value={project} maxLength={2000} onChange={(e) => setProject(e.target.value)} /></label>
    <label>Proposal <input value={proposal} maxLength={20} placeholder="123456" onChange={(e) => setProposal(e.target.value)} /></label>
    <label>Priority <input type="number" min="-1000000" max="1000000" step="1" value={priority} onChange={(e) => setPriority(e.target.value)} /></label>
    {columns.map(([k, v], i) => <div className="sample-column" key={i}>
      <input aria-label={`Name of field ${i + 1}`} value={k} maxLength={128} onChange={(e) => change(i, 0, e.target.value)} />
      <input aria-label={`Value of field ${i + 1}`} value={String(v)} maxLength={2000} onChange={(e) => change(i, 1, e.target.value)} />
      <button type="button" aria-label={`Remove field ${k}`} onClick={() => setColumns(columns.filter((_, n) => n !== i))}>×</button>
    </div>)}
    <button type="button" onClick={() => setColumns([...columns, ['', '']])}>Add a field</button>
    <div className="actions">
      <button type="submit" disabled={busy || !name.trim()}>Save changes</button>
      <button type="button" onClick={close}>Cancel</button>
    </div>
    {problem && <small role="alert">{problem}</small>}
    <details>
      <summary>Saved position{md.past_positions?.length > 0 && ` and ${md.past_positions.length} earlier`}</summary>
      {opened.nominal?.frame === 'lab' && !opened.refined && <>
        {['X', 'Y', 'Z'].map((label, i) => <label key={label}>Fine stage {label} (µm)
          <input type="number" step="any" value={xyz[i]} onChange={(e) => setXYZ(xyz.map((v, j) => (j === i ? e.target.value : v)))} /></label>)}
        <button type="button" disabled={busy || xyz.some((v) => v === '' || !Number.isFinite(Number(v)))}
          onClick={() => window.confirm(`Save the fine stage (piezo) ${xyz.join(', ')} µm for ${opened.name}? Nothing moves.`)
            && send({ op: 'position', xyz: xyz.map(Number) })}>Save typed position</button>
      </>}
      {opened.refined && <p>From alignment: {place(opened.refined)} µm</p>}
      {md.past_positions?.length > 0 && <ul>{md.past_positions.toReversed().map((p, i) => <li key={i}>
        <small>Until {when(p.until)} on {p.holder || 'no holder'}: {place(p.refined || p.nominal)} µm</small></li>)}</ul>}
    </details>
  </form>;
}
