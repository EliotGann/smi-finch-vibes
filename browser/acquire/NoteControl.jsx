import React, { useEffect, useRef, useState } from 'react';
import { request } from './app';
import { usePassing } from './usePassing';

const WHERE = { scan: 'the scan that runs now', next: 'the next scan', either: 'the scan that runs now, or with the next one' };
const bytes = (text) => new TextEncoder().encode(text).length;

export function when(seconds, now = new Date()) {
  const at = new Date(seconds * 1000), day = at.toDateString() === now.toDateString();
  return at.toLocaleString([], { ...(day ? {} : { day: 'numeric', month: 'short' }), hour: '2-digit', minute: '2-digit' });
}

export function whyOff(note) {
  return !note.set_up ? 'Finch has no address for the notes recorder yet.' : !note.ioc ? 'The notes recorder does not answer.'
    : note.worker === false ? 'The worker does not offer notes yet. Reload its profile.' : 'There is no connection to the queue.';
}

// Looks every few seconds and keeps what it saw when one look fails; after a while it says nothing is known.
function useNotes() {
  const [note, setNote] = useState(null), [again, setAgain] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    let timer, failed = 0;
    async function look() {
      try {
        const found = await (await request('note-state', controller.signal)).json();
        if (!controller.signal.aborted) setNote(found);
        failed = 0;
      } catch {
        if (!controller.signal.aborted && ++failed >= 5) setNote(null);
      }
      if (!controller.signal.aborted) timer = setTimeout(look, 3000);
    }
    look();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [again]);
  return [note, () => setAgain((n) => n + 1)];
}

function Typing({ focus, label, limit, value, set, enter, placeholder, busy, off, children }) {
  const size = bytes(value);
  return <div className="note-line">
    <label>{label}
      <input autoFocus={focus} aria-label={label} value={value} placeholder={placeholder} disabled={Boolean(busy)} onChange={(e) => set(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && !off && enter()}
        aria-invalid={size > limit} /></label>
    {children}
    {size > limit * 0.8 && <small className={size > limit ? 'note-over' : ''} role="status">{size > limit ? `Too long by ${size - limit} ${size - limit === 1 ? 'letter' : 'letters'}` : `${limit - size} ${limit - size === 1 ? 'letter' : 'letters'} left`}</small>}
  </div>;
}

// A line to type a remark or the present condition, from every page of Control. It sits in the queue bar and takes no room until opened.
export default function NoteControl({ staff }) {
  const [note, reload] = useNotes();
  const [open, setOpen] = useState(false), [remark, setRemark] = useState(''), [draft, setDraft] = useState(null);
  const [busy, setBusy] = useState(''), [problem, setProblem] = useState(''), [done, setDone] = usePassing(10);
  const box = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const close = (e) => {
      if (e.key === 'Escape' || (e.type === 'pointerdown' && !box.current?.contains(e.target))) setOpen(false);
    };
    document.addEventListener('keydown', close);
    document.addEventListener('pointerdown', close);
    return () => {
      document.removeEventListener('keydown', close);
      document.removeEventListener('pointerdown', close);
    };
  }, [open]);
  const typed = remark.trim() !== '' || draft !== null; // text that was typed stays in view, whatever happens to the recorder
  const shown = Boolean(note && (note.usable || staff || typed));
  useEffect(() => { if (!shown) setOpen(false); }, [shown]);
  if (!shown) return null;
  const now = note.condition?.text || '', cond = draft ?? now, off = !note.usable || Boolean(busy);
  async function send(kind, text) {
    setBusy(kind);
    setProblem('');
    setDone('');
    try {
      const reply = await (await request('note', undefined, 'POST', { kind, text })).json();
      if (kind === 'remark') setRemark('');
      else setDraft(null);
      setDone(reply.cut ? `Recorded, but the text was cut: ${reply.message}` : kind === 'remark' ? 'Recorded.' : text ? 'The condition is set.' : 'The condition has ended.');
      reload();
    } catch (err) {
      setProblem(`${err.message}. Your text is still in the line.`);
    } finally {
      setBusy('');
    }
  }
  const sendRemark = () => remark.trim() && send('remark', remark.trim());
  const setCondition = () => cond.trim() && send('condition', cond.trim());
  const last = (note.recent || []).slice(0, 5);
  return <div className="note-box" ref={box}>
    <button className={`note-button${open ? ' open' : ''}${note.usable ? '' : ' off'}`} aria-expanded={open} aria-label={`Note. ${note.condition ? `Condition: ${now}` : 'No condition'}`}
      title={note.usable ? `Write a remark, or what is true now, so that it is kept with your scans${note.condition ? `\n\nCondition: ${now}\n${note.condition.info}` : ''}` : `Notes are off. ${whyOff(note)}`} onClick={() => setOpen(!open)}>
      <b>Note</b>{typed && <i className="note-unsent" />}
      <small className={note.condition ? 'on' : ''}>{note.condition ? `Condition: ${now}` : note.usable ? 'No condition' : 'off'}</small></button>
    {open && <div className="status-details note-panel" role="dialog" aria-label="Note for the scans">
      <strong>Note for the scans</strong>
      {!note.usable && <p className="note-off" role="status">Notes are off. {whyOff(note)}</p>}
      {(note.usable || typed) && <>
        <Typing focus label="Remark" limit={note.limits.remark} value={remark} set={setRemark} enter={sendRemark} busy={busy} off={off} placeholder="for example: the film delaminated now">
          <button className="primary" disabled={off || !remark.trim() || bytes(remark) > note.limits.remark} onClick={sendRemark}>Send</button></Typing>
        <small>Kept once, with the time and your name, with {WHERE[note.keeps]}.</small>
        <Typing label="Condition" limit={note.limits.condition} value={cond} set={setDraft} enter={setCondition} busy={busy} off={off} placeholder="for example: -0.5 V">
          <button className="primary" disabled={off || draft === null || !cond.trim() || cond.trim() === now || bytes(cond) > note.limits.condition} onClick={setCondition}>Set</button>
          <button disabled={off || !now} onClick={() => send('condition', '')}>End</button></Typing>
        <small>What is true now. It stays until you change or end it and goes with every scan from now on, also scans already waiting in the queue.
          {note.condition && ` Condition ${note.condition.info}.`}</small>
      </>}
      {problem && <p className="note-problem" role="alert">{problem}</p>}
      {done && !problem && <p role="status">{done}</p>}
      {note.usable && <>
        {note.pending > 0 && <small>{note.pending === 1 ? '1 remark waits' : `${note.pending} remarks wait`} for the next scan.</small>}
        <strong>Last remarks</strong>
        {note.recent_unreadable && <small>The list of remarks cannot be read now.</small>}
        {!note.recent_unreadable && !last.length && <small>No remarks yet.</small>}
        <ul className="note-list">{last.map((r) => <li key={r.n}><time dateTime={new Date(r.time * 1000).toISOString()}>{when(r.time)}</time>
          <b>{r.who || '(no name)'}</b><span>{r.text}</span></li>)}</ul>
      </>}
    </div>}
  </div>;
}
