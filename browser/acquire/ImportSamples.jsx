import React, { useEffect, useState } from 'react';

const ROLES = [['name', 'Sample name'], ['holder', 'Holder'], ['notes', 'Details'], ['project', 'Project']];
const some = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

function read(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.slice(reader.result.indexOf(',') + 1));
    reader.onerror = () => reject(Error('The file could not be read.'));
    reader.readAsDataURL(file);
  });
}

// Choose or paste a list, check what it would do, then import. Nothing is saved before the last step.
export default function ImportSamples({ request, edit, proposal, done, close }) {
  const [source, setSource] = useState(null), [table, setTable] = useState(null), [roles, setRoles] = useState({});
  const [check, setCheck] = useState(null), [problem, setProblem] = useState(''), [busy, setBusy] = useState(false);
  const spec = table && { op: 'import', headers: table.headers, rows: table.rows, roles };
  async function load(body) {
    setBusy(true);
    setProblem('');
    setTable(null);
    setCheck(null);
    try {
      const found = await (await request('sample-sheet', undefined, 'POST', body)).json();
      setSource(body);
      setTable(found);
      setRoles(found.roles);
    } catch (err) {
      setProblem(err.message);
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    if (!table || roles.name === undefined) return;
    let current = true;
    setCheck(null);
    setProblem('');
    edit({ ...spec, dry_run: true }).then((reply) => current && setCheck(reply), (err) => current && setProblem(err.message));
    return () => { current = false; };
  }, [table, roles, proposal]);
  async function save() {
    setBusy(true);
    setProblem('');
    try {
      const reply = await edit({ ...spec, dry_run: false });
      done(`Imported: ${some(reply.new, 'new sample')}, ${reply.changed} updated.`);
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
          if (file) read(file).then((data) => load({ data }), (err) => setProblem(err.message));
        }} /></label>
      <label>or paste cells copied from a spreadsheet <textarea aria-label="Paste cells" rows={1} disabled={busy} value=""
        placeholder="Click here and press Ctrl+V" onChange={() => {}}
        onPaste={(e) => {
          e.preventDefault();
          load({ text: e.clipboardData.getData('text/plain') });
        }} /></label>
      <button onClick={close}>Close</button>
    </div>
    {problem && <p role="alert">{problem}</p>}
    {table && <>
      <div className="actions">
        {table.sheets.length > 1 && <label>Sheet <select value={table.sheet} disabled={busy} onChange={(e) => load({ ...source, sheet: e.target.value })}>
          {table.sheets.map((s) => <option key={s}>{s}</option>)}</select></label>}
        {ROLES.map(([role, label]) => <label key={role}>{label} <select aria-label={`Column for ${label.toLowerCase()}`} value={roles[role] ?? ''}
          onChange={(e) => {
            const { [role]: _, ...rest } = roles;
            setRoles(e.target.value === '' ? rest : { ...rest, [role]: Number(e.target.value) });
          }}>
          <option value="">{role === 'name' ? 'Choose…' : 'Not in the list'}</option>
          {table.headers.map((h, i) => <option key={i} value={i}>{h}</option>)}</select></label>)}
      </div>
      <div className="sample-table preview"><table>
        <thead><tr>{table.headers.map((h, i) => <th key={i}>{h}</th>)}</tr></thead>
        <tbody>{table.rows.slice(0, 6).map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j}>{v === null ? '' : String(v)}</td>)}</tr>)}</tbody>
      </table></div>
      <small>{table.rows.length > 6 && `First 6 of ${table.rows.length} rows. `}The other columns are kept with each sample and go into the metadata of its scans.</small>
      {roles.name === undefined && <p>Choose the column with the sample names.</p>}
      {check && <div role="status">
        <p><b>{some(check.new, 'new sample')}</b>, {check.changed} to update, {check.same} unchanged, for {proposal || 'no proposal'}.
          {check.new_holders.length > 0 && ` Creates ${some(check.new_holders.length, 'holder')}: ${check.new_holders.join(', ')}.`}
          {' '}Saved positions stay as they are.</p>
        {check.kept_holder > 0 && <p>{some(check.kept_holder, 'sample is', 'samples are')} already on another holder and will stay there. Move them on this page if the list is right.</p>}
        {check.rows.length > 0 && <details><summary>What changes</summary><ul>{check.rows.map((r) =>
          <li key={r.name}><b>{r.name}</b> {r.fields.join(', ') || 'joins its holder'}</li>)}</ul></details>}
        <button disabled={busy || !(check.new + check.changed)} onClick={save}>{busy ? 'Importing…' : `Import ${some(check.new + check.changed, 'sample')}`}</button>
      </div>}
    </>}
  </section>;
}
