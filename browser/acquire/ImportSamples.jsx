import React, { useEffect, useState } from 'react';
import { readOurs, setOurs } from './owner';

const ROLES = [['name', 'sample_name'], ['project', 'project_name'], ['proposal', 'proposal_id'], ['holder', 'Holder'], ['owner', 'Whose (group or person)'], ['notes', 'Details'],
  ['piezo_x', 'Position X, fine stage (µm)'], ['piezo_y', 'Position Y, fine stage (µm)'], ['piezo_z', 'Position Z, fine stage (µm)'], ['piezo_th', 'Angle, fine stage (°)'],
  ['stage_x', 'Position X, coarse stage (mm)'], ['stage_y', 'Position Y, coarse stage (mm)'], ['stage_z', 'Position Z, coarse stage (mm)']];
const label = (role) => ROLES.find(([key]) => key === role)[1];
const some = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const MICRO = { nm: 0.001, um: 1, mm: 1000, cm: 10000, m: 1000000 }; // of a micrometre
const UNIT_WORDS = { um: 'micrometres (µm)', mm: 'millimetres (mm)', cm: 'centimetres', m: 'metres', nm: 'nanometres' };
const AXES = ['x', 'y', 'z'];
const MEMORY = 'smi.columns'; // what was answered for a heading, for the next list that has it

const recalled = () => { try { return JSON.parse(localStorage.getItem(MEMORY)) || {}; } catch { return {}; } };

// The columns of the positions, read on the other stage or in another unit so that they all fit: offered where the refusal is.
// A heading that names its unit keeps it (59 mm is not 59 µm); only the stage changes. Without a unit, a small list may be millimetres.
export function offers(table, roles, units, limits, small = false) {
  const cols = AXES.flatMap((a) => ['piezo', 'stage'].flatMap((k) => (roles[`${k}_${a}`] !== undefined ? [{ a, k, i: roles[`${k}_${a}`] }] : [])));
  if (!cols.length || !limits || !Object.keys(limits).length) return [];
  const unitOf = (c) => units[c.i] || (c.k === 'piezo' ? 'um' : 'mm');
  const named = cols.every((c) => units[c.i]);
  const values = (i) => table.rows.map((r) => parseFloat(String(r[i] ?? '').replace('\u2212', '-'))).filter(Number.isFinite);
  const fits = (k, unit) => cols.every((c) => {
    const [low, high] = limits[`${k}_${c.a}`] || [-Infinity, Infinity], factor = MICRO[unit] / (k === 'piezo' ? 1 : 1000);
    return values(c.i).every((v) => v * factor >= low && v * factor <= high);
  });
  const same = (k, unit) => cols.every((c) => c.k === k && unitOf(c) === unit);
  const bigger = (unit) => MICRO[unit] > MICRO[unitOf(cols[0])];
  return ['stage', 'piezo'].flatMap((k) => ['um', 'mm'].filter((unit) => !same(k, unit) && (named ? cols.every((c) => unitOf(c) === unit) : !small || bigger(unit)) && fits(k, unit)).map((unit) => ({
    k, unit, text: `Read the positions as ${UNIT_WORDS[unit]} of the ${k === 'piezo' ? 'fine' : 'coarse'} stage${MICRO[unit] / (k === 'piezo' ? 1 : 1000) !== 1 ? ` (converted to ${k === 'piezo' ? 'µm' : 'mm'})` : ''}: all of them fit` })));
}

function read(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.slice(reader.result.indexOf(',') + 1));
    reader.onerror = () => reject(Error('The file could not be read.'));
    reader.readAsDataURL(file);
  });
}

// Green has a set meaning, yellow probably has one and waits for an answer, the rest is kept as it is.
function Heading({ header, role, likely, set, refuse }) {
  return <th className={role ? 'known' : likely ? 'likely' : ''}>
    <span>{header}</span>
    {likely ? <div className="suggestion">Import as <b>{label(likely)}</b>?
      <button onClick={() => set(likely)}>Yes</button><button onClick={refuse}>No</button></div>
      : <select aria-label={`Meaning of ${header}`} value={role || ''} onChange={(e) => set(e.target.value)}>
        <option value="">Keep as {header}</option>
        {ROLES.map(([key, text]) => <option key={key} value={key}>{role === key ? '✓ ' : ''}{text}</option>)}</select>}
  </th>;
}

// Choose or paste a list, check what it would do, then import. Nothing is saved before the last step.
export default function ImportSamples({ request, edit, proposal, holders = [], mounted, done, close }) {
  const [source, setSource] = useState(null), [table, setTable] = useState(null), [roles, setRoles] = useState({}), [likely, setLikely] = useState({});
  const [check, setCheck] = useState(null), [problem, setProblem] = useState(''), [busy, setBusy] = useState(false);
  const [skip, setSkip] = useState([]), [bar, setBar] = useState(''), [there, setThere] = useState(false);
  const [answer, setAnswer] = useState({}), [fresh, setFresh] = useState({}), [same, setSame] = useState(''), [checking, setChecking] = useState(false), [whose, setWhose] = useState('');
  const [units, setUnits] = useState({}), [refused, setRefused] = useState({}), [recalledN, setRecalledN] = useState(0);
  const toBars = (clashes = []) => Object.fromEntries(clashes.map((c) => [c.name, answer[c.name] === 'add' ? 'add' : answer[c.name] === 'new' ? (fresh[c.name] ?? `${c.name} (2)`).trim() : '']));
  const spec = table && { op: 'import', headers: table.headers, rows: table.rows, roles, skip, holder: bar, owner: whose.trim(), units, names: same, bars: toBars(check?.clashes) };
  const roleOf = (map, i) => Object.keys(map).find((role) => map[role] === i);
  const kept = table ? table.headers.filter((h, i) => roleOf(roles, i) === undefined) : [];
  const unanswered = (check?.clashes || []).filter((c) => !answer[c.name]);
  const fix = check && table && (check.beyond?.length || check.millimetres) ? offers(table, roles, units, check.limits, !check.beyond?.length) : [];
  const waiting = Object.keys(likely).length, homeless = !table || roles.holder === undefined || table.rows.some((r) => r[roles.name] != null && r[roles.holder] == null);
  const without = (map, i, role) => Object.fromEntries(Object.entries(map).filter(([r, n]) => n !== i && r !== role));
  function give(i, role) {
    setLikely(without(likely, i, role));
    setRoles({ ...without(roles, i, role), ...(role ? { [role]: i } : {}) });
  }
  // What was answered for a heading last time is used again for the same heading: its meaning and its unit.
  function recall(found) {
    const memory = recalled(), r = { ...found.roles }, l = { ...found.likely }, u = { ...found.units };
    let n = 0;
    found.headers.forEach((h, i) => {
      const m = memory[h.trim().toLowerCase()];
      if (!m) return;
      const taken = Object.entries(r).some(([role, at]) => role === m.role && at !== i);
      if (m.role && taken) return;
      Object.keys(r).forEach((k) => r[k] === i && delete r[k]);
      Object.keys(l).forEach((k) => l[k] === i && delete l[k]);
      if (m.role) r[m.role] = i;
      if (m.unit) u[i] = m.unit; else delete u[i];
      n += 1;
    });
    return [r, l, u, n];
  }
  function remember() {
    const memory = recalled();
    table.headers.forEach((h, i) => {
      const role = roleOf(roles, i);
      if (role || refused[i]) memory[h.trim().toLowerCase()] = { role: role || '', ...(units[i] ? { unit: units[i] } : {}) };
    });
    localStorage.setItem(MEMORY, JSON.stringify(memory));
  }
  function reread(o) {
    const next = { ...roles }, u = { ...units }, moved = [];
    for (const a of AXES) for (const k of ['piezo', 'stage']) { const i = roles[`${k}_${a}`]; if (i !== undefined) { delete next[`${k}_${a}`]; moved.push([a, i]); } }
    moved.forEach(([a, i]) => { next[`${o.k}_${a}`] = i; u[i] = o.unit; });
    setRoles(next);
    setUnits(u);
  }
  async function load(body, name = '') {
    setBusy(true);
    setProblem('');
    setTable(null);
    setCheck(null);
    setSkip([]);
    setAnswer({});
    setFresh({});
    setSame('');
    setRefused({});
    try {
      const found = await (await request('sample-sheet', undefined, 'POST', body)).json();
      setSource(body);
      setTable(found);
      const [r, l, u, n] = recall(found);
      setRoles(r);
      setLikely(l);
      setUnits(u);
      setRecalledN(n);
      setBar(found.rows.length <= 20 ? name : ''); // a short list is one bar; a long one is spread over bars afterwards
    } catch (err) {
      setProblem(err.message);
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    if (!table || waiting || roles.name === undefined) {
      setCheck(null);
      return undefined;
    }
    let current = true;
    setProblem('');
    setChecking(true); // what was checked stays in view, so that a field in it keeps the focus while it is typed in
    edit({ ...spec, dry_run: true }).then((reply) => current && (setCheck(reply), setChecking(false)), (err) => current && (setProblem(err.message), setChecking(false)));
    return () => { current = false; };
  }, [table, roles, waiting, proposal, skip, bar, whose, same, JSON.stringify([answer, fresh])]);
  async function save() {
    setBusy(true);
    setProblem('');
    try {
      const reply = await edit({ ...spec, dry_run: false });
      let stage = '';
      if (there && reply.home !== mounted) {
        stage = await edit({ op: 'mount', holder_id: reply.home, previous: mounted ?? null }).then(
          () => ` ${bar.trim()} is now recorded as on the stage.`, (err) => ` ${bar.trim()} could not be recorded as on the stage: ${err.message} Choose it under “On the stage”.`);
      }
      if (whose.trim() && !readOurs().name) setOurs({ name: whose });
      remember();
      done(`Imported: ${some(reply.new, 'new sample')}, ${reply.changed} updated.${reply.renamed?.length ? ` Added again under another name: ${reply.renamed.map(([a, b]) => `${a} as ${b}`).slice(0, 3).join(', ')}.` : ''}${stage}`, Object.keys(reply.proposals).some((p) => p && p !== proposal));
    } catch (err) {
      setProblem(err.message);
      setBusy(false);
    }
  }
  return <section className="import-samples" aria-label="Import samples">
    <div className="actions">
      <label>Excel or CSV file <input type="file" accept=".xlsx,.xlsm,.csv,.tsv,.txt" disabled={busy}
        onChange={async (e) => {
          const [file] = e.target.files;
          if (file) {
            read(file).then((data) => load({ data }, file.name.replace(/\.[^.]*$/, '')), (err) => setProblem(err.message));
          }
        }} /></label>
      <label>or paste cells copied from a spreadsheet <textarea aria-label="Paste cells" rows={1} disabled={busy} value=""
        placeholder="Click here and press Ctrl+V" onChange={() => {}}
        onPaste={(e) => {
          e.preventDefault();
          load({ text: e.clipboardData.getData('text/plain') });
        }} /></label>
      <button onClick={close}>Close</button>
    </div>
    {!table && <small>One row for each sample, with headings. Useful ones: name, bar, x, y, z (µm, fine stage), hexa x (mm, coarse stage), exposure, length, points, notes. All others are kept with the data.</small>}
    {problem && <p role="alert">{problem}</p>}
    {table && <>
      <div className="actions">
        {table.sheets.length > 1 && <label>Sheet <select value={table.sheet} disabled={busy} onChange={(e) => load({ ...source, sheet: e.target.value })}>
          {table.sheets.map((s) => <option key={s}>{s}</option>)}</select></label>}
      </div>
      <div className="sample-table preview"><table>
        <thead><tr>{table.headers.map((h, i) => <Heading key={i} header={h} role={roleOf(roles, i)} likely={roleOf(likely, i)}
          set={(role) => give(i, role)} refuse={() => { setRefused({ ...refused, [i]: true }); give(i, ''); }} />)}</tr></thead>
        <tbody>{table.rows.slice(0, 6).map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j}>{v === null ? '' : String(v)}</td>)}</tr>)}</tbody>
      </table></div>
      <small>{table.rows.length > 6 && `First 6 of ${table.rows.length} rows. `}Green columns get the standard names used for searching. The others keep their own names in the metadata of each scan.{recalledN > 0 && ` The answers of last time were used for ${some(recalledN, 'column')}.`}</small>
      {waiting > 0 && <p className="likely-note">Answer the {waiting === 1 ? 'yellow column' : `${waiting} yellow columns`} to continue.
        {waiting > 1 && <button onClick={() => { setRoles({ ...roles, ...likely }); setLikely({}); }}>Yes to all {waiting}</button>}</p>}
      {!waiting && roles.name === undefined && <p>Choose sample_name under the column with the sample names.</p>}
      {!waiting && roles.name !== undefined && <div className="actions"><label>Whose samples (group or person) <input aria-label="Whose samples" maxLength={128} placeholder="Such as: Lee group" value={whose} onChange={(e) => setWhose(e.target.value)} /></label>
        {!whose.trim() && readOurs().name && <button type="button" onClick={() => setWhose(readOurs().name)}>Use “{readOurs().name}”</button>}
        <small>{roles.owner === undefined ? 'Kept with each sample and bar, shown in the plan and the queue, and written into the data of each scan.' : 'For rows where the list names nobody.'}</small></div>}
      {!waiting && roles.name !== undefined && homeless && <div className="actions import-bar">
        <label>{roles.holder === undefined ? 'These samples are on the bar or holder' : 'Samples without a holder in the list go on'} <input list="import-holders" value={bar} maxLength={128} placeholder="Such as: Bar 1" onChange={(e) => setBar(e.target.value)} /></label>
        <datalist id="import-holders">{holders.map((h) => <option key={h.id} value={h.name} />)}</datalist>
        {bar.trim() && holders.find((h) => h.id === mounted)?.name !== bar.trim() && <label className="check"><input type="checkbox" checked={there} onChange={(e) => setThere(e.target.checked)} /> It is on the stage now</label>}
        {!bar.trim() && roles.holder === undefined && <small className="why">No bar named: they are imported without a bar. Afterwards Finch offers to spread them over bars.</small>}
      </div>}
      {check && <div role="status">
        <p><b>{some(check.new, 'new sample')}</b>, {check.changed} to update, {check.same} unchanged, for {Object.entries(check.proposals).map(([p, n]) => `${p || 'no proposal'}${Object.keys(check.proposals).length > 1 ? ` (${n})` : ''}`).join(', ')}.
          {check.new_holders.length > 0 && ` Creates ${some(check.new_holders.length, 'holder')}: ${check.new_holders.join(', ')}.`}
          {' '}{check.positions > 0 ? `${some(check.positions, 'position')} from the list, to be confirmed on the camera.` : 'Saved positions stay as they are.'}
          {kept.length > 0 && ` Kept with the data only: ${kept.join(', ')}.`}
          {check.positions_kept > 0 && ` ${some(check.positions_kept, 'sample keeps its', 'samples keep their')} own position, because someone saved or confirmed it.`}</p>
        {check.converted?.length > 0 && <p role="status">Converted: {check.converted.map((c) => `${c.column} from ${c.unit.replace('um', 'µm')} to ${c.role.startsWith('piezo') ? 'µm' : 'mm'} (× ${+c.factor.toPrecision(6)})`).join('; ')}.</p>}
        {check.clashes?.length > 0 && <ul className="bar-clashes" aria-label="Bars that exist already">{check.clashes.map((c) => <li key={c.name} role="group" aria-label={`Bar ${c.name}`}>
          <span><b>{c.name}</b> has {some(c.have, 'sample')} already, and the list adds {c.new}.</span>
          <label className="check"><input type="radio" name={`bar-${c.name}`} checked={answer[c.name] === 'add'} onChange={() => setAnswer({ ...answer, [c.name]: 'add' })} /> Add to it ({c.have + c.new})</label>
          <label className="check"><input type="radio" name={`bar-${c.name}`} checked={answer[c.name] === 'new'} onChange={() => setAnswer({ ...answer, [c.name]: 'new' })} /> Make a new bar called
            <input aria-label={`Name of the new bar for ${c.name}`} maxLength={128} value={fresh[c.name] ?? `${c.name} (2)`} onChange={(e) => setFresh({ ...fresh, [c.name]: e.target.value })} onFocus={() => setAnswer({ ...answer, [c.name]: 'new' })} /></label>
        </li>)}</ul>}
        {check.matched > 0 && <div className="actions" role="group" aria-label="Names that are in the list already">
          <span>{some(check.matched, 'name is', 'names are')} in the list already: {check.matched_rows.map((m) => `${m.name}${m.bar || m.owner ? ` (${[m.bar && `on ${m.bar}`, m.owner && `${m.owner}’s`].filter(Boolean).join(', ')})` : ''}`).join(', ')}{check.matched > check.matched_rows.length ? ' …' : ''}.
            {check.foreign > 0 && <b> {check.foreign === 1 ? 'It is' : `${check.foreign} of them are`} on another bar or another person’s than the list says. Are they the same samples? Nothing is chosen for you.</b>}</span>
          <label className="check"><input type="radio" name="same-names" checked={same === 'update' || (!same && !check.foreign)} onChange={() => setSame('update')} /> They are the same samples: update them</label>
          <label className="check"><input type="radio" name="same-names" checked={same === 'new'} onChange={() => setSame('new')} /> Other samples: add them as new, with (2) after the name</label>
        </div>}
        {fix.length > 0 && <div className="actions unit-offers" role="group" aria-label="Another unit or stage">{fix.map((o) => <button key={`${o.k}-${o.unit}`} className="primary" onClick={() => reread(o)}>{o.text}</button>)}</div>}
        {check.millimetres && <p role="alert">These positions are all below 100. The fine stage counts in micrometres (µm): are they in millimetres? Then correct the list, or choose the coarse stage.</p>}
        {check.beyond?.length > 0 && <p role="alert">{some(check.beyond.length, 'position is', 'positions are')} outside what the stage can reach and will be left out: {check.beyond.slice(0, 3).join('; ')}{check.beyond.length > 3 && ' …'}.{check.wide && ' Long bars move with the coarse stage, which counts in millimetres (164932 µm is 164.932 mm).'}</p>}
        {Object.keys(check.access).length > 0 && <ul className="proposal-check" aria-label="Proposals in this list">
          {Object.entries(check.access).map(([p, a]) => <li key={p} className={a.ok ? 'ok' : a.exists === false ? 'missing' : 'closed'}>
            <span>{a.ok ? '✓' : '⚠'} <b>{p}</b> ({some(check.proposals[p], 'sample')}) {a.ok ? a.title : `${a.reason}.`}
              {!a.ok && a.exists !== false && ' These can be imported now, but not measured until that is solved.'}</span>
            {!a.ok && <label className="check"><input type="checkbox" checked={skip.includes(p)}
              onChange={(e) => setSkip(e.target.checked ? [...skip, p] : skip.filter((q) => q !== p))} /> Leave these out</label>}
          </li>)}</ul>}
        {check.kept_holder > 0 && <p>{some(check.kept_holder, 'sample is', 'samples are')} already on another holder and will stay there. Move them on this page if the list is right.</p>}
        {check.rows.length > 0 && <details><summary>What changes</summary><ul>{check.rows.map((r) =>
          <li key={r.name}><b>{r.name}</b> {r.fields.join(', ') || 'joins its holder'}</li>)}</ul></details>}
        <div className="actions">
          <button disabled={busy || checking || !(check.new + check.changed) || unanswered.length > 0 || check.need_names || Object.entries(check.access).some(([p, a]) => a.exists === false && !skip.includes(p))} onClick={save}>{busy ? 'Importing…' : `Import ${some(check.new + check.changed, 'sample')}`}</button>
          {unanswered.length > 0 && <small className="why">First say what to do with {unanswered.map((c) => c.name).join(', ')}.</small>}
          {check.need_names && <small className="why">First say whether the names that are in the list already are the same samples.</small>}
        </div>
      </div>}
    </>}
  </section>;
}
