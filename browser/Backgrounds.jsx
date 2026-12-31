import React, { useEffect, useState } from 'react';
import { ErrorText, request, useData } from './ui';
import { known, links, scanLabel } from './scans';

// Say afterwards which scan is the background (empty capillary, bare substrate, a spot beside the sample) of the selected
// scans, see the factor, suggest it from the beam, undo it. Folded: most of the time nothing here is needed.
export default function Backgrounds({ uids, changed }) {
  const [choice, setChoice] = useState(''), [note, setNote] = useState(''), [busy, setBusy] = useState(false);
  const candidates = useData(uids.length ? 'reference-candidates' : null, { uid: uids[0] }).result?.candidates || [];
  const listed = candidates.filter((c) => !uids.includes(c.uid));
  const others = [...known.values()].filter((r) => r.uid && !uids.includes(r.uid) && !listed.some((c) => c.uid === r.uid)).slice(0, 60);
  const connected = uids.filter((u) => links.has(u));
  useEffect(() => setNote(''), [uids.join()]);
  const names = () => Object.fromEntries([...uids, choice].filter(Boolean).map((u) => [u, scanLabel(u)]));
  async function act(work) {
    setBusy(true);
    try {
      await work();
      setNote('');
      changed();
    } catch (e) {
      setNote(e.message);
    } finally {
      setBusy(false);
    }
  }
  return <details className="backgrounds" open={connected.length > 0}>
    <summary>Backgrounds{connected.length ? ` (${connected.length} connected)` : ''}</summary>
    <p><small>A background is a scan of the same kind without the sample, or beside it. Choose the scans above, then their background here:
      energy, WAXS arc and incidence angle have to agree. Nothing is written to the data; Compare I(q) and the export use the connection.</small></p>
    {connected.map((u) => <BackgroundRow key={u} uid={u} link={links.get(u)} changed={changed} act={act} />)}
    <div className="actions">
      <label>Background of the selected scans <select value={choice} onChange={(e) => setChoice(e.target.value)}>
        <option value="">Choose a scan…</option>
        {listed.length > 0 && <optgroup label="Suggested">{listed.map((c) => <option key={c.uid} value={c.uid}>#{c.scan_id} {c.name.slice(0, 40)} ({c.reasons.join(', ')})</option>)}</optgroup>}
        {others.length > 0 && <optgroup label="Other scans in the list">{others.map((r) => <option key={r.uid} value={r.uid}>{scanLabel(r.uid)}</option>)}</optgroup>}
      </select></label>
      <button disabled={busy || !choice || !uids.length} onClick={() => act(() => request('reference-set', { uids, reference: choice, names: names() }))}>
        This is their background</button>
    </div>
    {note && <p role="alert">{note}</p>}
  </details>;
}

function BackgroundRow({ uid, link, changed, act }) {
  const [text, setText] = useState(String(link.factor)), [hint, setHint] = useState('');
  useEffect(() => setText(String(link.factor)), [link.factor]);
  const factor = Number(text.replace(',', '.')), valid = Number.isFinite(factor) && factor > 0;
  return <div className="background-row actions">
    <span>{scanLabel(uid)} · background {link.reference_name || link.reference.slice(0, 8)} ×</span>
    <input type="text" inputMode="decimal" size="6" aria-label={`Factor for ${scanLabel(uid)}`} aria-invalid={!valid} value={text}
      onChange={(e) => setText(e.target.value)} onBlur={() => valid && factor !== link.factor && act(() => request('reference-factor', { uid, factor }))} />
    <button title="From the beam monitor readings of both scans, and their exposure times" onClick={() => act(async () => {
      const { verdicts } = await request('reference-check', { uids: [uid], reference: link.reference });
      const suggestion = verdicts[uid]?.suggestion;
      if (!suggestion) { setHint('Not both scans have the same beam monitor, so nothing can be suggested.'); return; }
      setHint(`Suggested ${suggestion.factor} (${suggestion.basis}).`);
      await request('reference-factor', { uid, factor: suggestion.factor });
    })}>Suggest from the beam</button>
    <button onClick={() => act(() => request('reference-remove', { uids: [uid] }))}>Undo</button>
    {hint && <small role="status">{hint}</small>}
  </div>;
}
