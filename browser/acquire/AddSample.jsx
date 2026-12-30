import React, { useEffect, useRef, useState } from 'react';

const NEW = '+';

// Opens where the user clicked, ready to type: name, Tab, details, Enter.
export default function AddSample({ at, position, holders, mounted, holder: first, save, close, typed, listed = [] }) {
  const [name, setName] = useState(''), [notes, setNotes] = useState('');
  const [holder, setHolder] = useState(first || (holders.length ? '' : NEW)), [newHolder, setNewHolder] = useState('');
  const [busy, setBusy] = useState(false), [problem, setProblem] = useState('');
  const input = useRef(null);
  useEffect(() => input.current.focus(), []);
  useEffect(() => {
    position.catch((err) => setProblem(err.message));
  }, [position]);
  const other = holder !== mounted, holderName = holder === NEW ? newHolder.trim() : holders.find((h) => h.id === holder)?.name;
  const ready = name.trim() && holderName;
  const spec = { name, notes, ...(holder === NEW ? { new_holder: newHolder } : { holder_id: holder }), mount: other };
  typed.current = ready && !busy ? spec : null; // the next Shift+click saves this one first
  async function submit(event) {
    event?.preventDefault();
    if (!ready || busy) return;
    setBusy(true);
    setProblem('');
    try {
      await save(spec, position);
      close();
    } catch (err) {
      setProblem(err.message);
      setBusy(false);
    }
  }
  const style = { left: Math.max(8, Math.min(at.x + 24, window.innerWidth - 360)), top: Math.max(8, Math.min(at.y - 40, window.innerHeight - 360)) };
  return <form className="add-sample" style={style} aria-label="Add a sample" onSubmit={submit}
    onKeyDown={(e) => {
      e.stopPropagation();
      if (e.key === 'Escape') close();
      if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) submit(e);
    }}>
    <label>Sample name <input ref={input} aria-label="New sample name" value={name} maxLength={128} onChange={(e) => setName(e.target.value)} list="listed-samples" /></label>
    <datalist id="listed-samples">{listed.map((s) => <option key={s.id} value={s.name} />)}</datalist>
    {listed.some((s) => s.name.toLowerCase() === name.trim().toLowerCase()) && <small>In the list already: it gets this position.</small>}
    <label>Details <textarea aria-label="New sample details" rows={2} value={notes} maxLength={2000} onChange={(e) => setNotes(e.target.value)} /></label>
    <label>Bar or holder <select aria-label="Holder of the new sample" value={holder} onChange={(e) => setHolder(e.target.value)}>
      {!holder && <option value="">Choose…</option>}
      {holders.map((h) => <option key={h.id} value={h.id}>{h.name}{h.id === mounted ? ' (on the stage)' : ''}</option>)}
      <option value={NEW}>New bar or holder…</option></select></label>
    {holder === NEW && <label>New bar or holder name <input value={newHolder} maxLength={128} onChange={(e) => setNewHolder(e.target.value)} /></label>}
    {other && holderName && <small>Saving also records {holderName} as the bar or holder on the stage.</small>}
    {problem && <small role="alert">{problem}</small>}
    <div className="actions">
      <button type="submit" disabled={!ready || busy}>{busy ? 'Saving…' : 'Save'}</button>
      <button type="button" onClick={close}>Cancel</button>
    </div>
  </form>;
}
