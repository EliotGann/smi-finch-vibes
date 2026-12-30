import React, { useEffect, useMemo, useRef, useState } from 'react';
import { usePoll } from './app';

const number = (session) => session?.replace('pass-', '');
const PENDING = ['starting', 'waiting', 'saving'];

// In the proposal drop-down: a button that opens into the list of proposals, then the Microsoft sign-in.
// The sign-in itself happens on Microsoft's page; a login under way shows again when this is reopened.
export default function LoginPanel({ request, staff }) {
  const [open, setOpen] = useState(false), popup = useRef(null);
  const [status] = usePoll('login-status', 1500);
  const [choices, setChoices] = useState(null), [picked, setPicked] = useState([]);
  const [special, setSpecial] = useState(false), [find, setFind] = useState(''), [problem, setProblem] = useState('');
  const [busy, setBusy] = useState(false), [seen, setSeen] = useState(false);
  useEffect(() => {
    if (!open) return;
    let current = true;
    request('login-choices').then((r) => r.json()).then((c) => current && setChoices(c),
      () => current && setProblem('The facility API did not answer, so the list is missing. You can still type proposal numbers.'));
    return () => { current = false; };
  }, [open]);
  useEffect(() => { if (!staff && special) { setSpecial(false); setPicked([]); } }, [staff, special]);
  const pending = PENDING.includes(status?.state);
  useEffect(() => { if (pending) { setSeen(true); setOpen(true); } }, [pending]);
  useEffect(() => {
    const page = popup.current;
    if (!page || page.closed) return;
    if (status?.state === 'waiting') {
      page.opener = null;
      page.location = status.url;
      popup.current = null;
    } else if (status?.state === 'failed') page.close();
  }, [status?.state, status?.url]);
  // Opened by the click itself, or the browser would block it; the address follows with the code.
  function signIn() {
    popup.current = window.open('about:blank', 'smi-login', 'popup,width=560,height=720');
    send({ proposals: picked }).then((sent) => !sent && popup.current?.close());
  }
  const list = (special ? choices?.commissioning : choices?.proposals) || [];
  const titles = useMemo(() => new Map([...(choices?.proposals || []), ...(choices?.commissioning || [])].map((p) => [p.id, p.title])), [choices]);
  const words = find.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = list.filter((p) => words.every((w) => `${p.id} ${p.title}`.toLowerCase().includes(w)));
  const typed = /^\d{6}$/.test(find.trim()) && !titles.has(find.trim()) ? find.trim() : null;
  const pick = (id) => setPicked(special ? [id] : picked.includes(id) ? picked.filter((p) => p !== id) : [...picked, id]);
  async function send(body) {
    setBusy(true);
    setProblem('');
    try {
      await request('login', undefined, 'POST', body);
      setSeen(true);
      return true;
    } catch (err) {
      setProblem(err.message);
      return false;
    } finally {
      setBusy(false);
    }
  }
  if (!open) return <button className="login-open" aria-expanded={false} onClick={() => setOpen(true)}>Log in to choose proposals…</button>;
  return <section className="login-panel" aria-label="Data collection login">
    {status && !status.active && <p><b>Nobody is logged in, so data cannot be taken.</b></p>}
    {status?.active && <p>Logged in: {status.user || 'unknown'}{status.named?.length > 1 && `, for ${status.named.map(number).join(', ')}`}</p>}
    {status?.state === 'waiting' ? <div className="login-code" role="status">
      <p>Enter this code in the Microsoft window: <strong>{status.code}</strong>{' '}
        <button onClick={() => navigator.clipboard.writeText(status.code)}>Copy</button></p>
      <p>No window? <a href={status.url} target="_blank" rel="noreferrer">Open the sign-in page</a></p>
      <p>Check the name before you sign in: the browser may remember someone else. Start no scan until this is finished.</p>
      <button disabled={busy} onClick={() => send({ cancel: true })}>Cancel</button>
    </div> : pending ? <p role="status">{status.message}</p> : <>
      {seen && ['done', 'failed', 'cancelled'].includes(status?.state) && <p role={status.state === 'failed' ? 'alert' : 'status'} className={`login-result ${status.state}`}>
        {status.message}{status.state === 'done' && status.active && '. The project name did not change; set it below.'}</p>}
      {staff && <label className="check"><input type="checkbox" checked={special} onChange={(e) => { setSpecial(e.target.checked); setPicked([]); }} />
        Commissioning (one proposal, on its own)</label>}
      <input type="search" aria-label="Find a proposal" placeholder="Find by number or title" value={find} onChange={(e) => setFind(e.target.value)} />
      <ul className="login-list" aria-label="Proposals">{shown.map((p) => <li key={p.id}><label>
        <input type={special ? 'radio' : 'checkbox'} name="login-proposal" checked={picked.includes(p.id)} onChange={() => pick(p.id)} />
        <b>{p.id}</b> <span>{p.title}</span></label></li>)}
        {typed && !special && <li><button onClick={() => { pick(typed); setFind(''); }}>Add {typed}, which is not in the list</button></li>}
        {!shown.length && !typed && <li>{choices ? 'Nothing matches. Type all six digits to add another proposal.' : problem ? '' : 'Loading…'}</li>}</ul>
      {picked.length > 0 && <div className="login-picked"><b>{picked.length === 1 ? 'Log in for' : 'Log in for these. Start with:'}</b>
        {picked.map((id, i) => <span key={id}>
          {picked.length > 1 && <input type="radio" aria-label={`Start with ${id}`} checked={!i} onChange={() => setPicked([id, ...picked.filter((p) => p !== id)])} />}
          {id} <small>{titles.get(id)}</small> <button aria-label={`Leave out ${id}`} onClick={() => setPicked(picked.filter((p) => p !== id))}>×</button></span>)}</div>}
      <div className="actions">
        <button className="primary" disabled={busy || !picked.length} onClick={signIn}>{picked.length > 1 ? `Log in for ${picked.length} proposals…` : 'Log in…'}</button>
        <button disabled={busy} onClick={() => setOpen(false)}>Cancel</button>
        {status?.active && <button disabled={busy} onClick={() => window.confirm('Log out? No data can be taken until someone logs in again.') && send({ logout: true })}>Log out</button>}
      </div>
      <small>List every proposal for the night{choices && `; these are valid in ${choices.cycle}`}. This replaces the present login, everywhere at SWAXS.</small>
    </>}
    {problem && <p role="alert">{problem}</p>}
  </section>;
}
