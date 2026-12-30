import React, { useEffect, useMemo, useRef, useState } from 'react';
import { usePoll } from './app';

const number = (session) => session?.replace('pass-', '');
// The facility API does not say whether a SAF is posted, so people have to check.
const REMINDER = 'Reminder: beamline staff must post the SAF of each experiment before it runs. “SAF approved” does not mean that it is posted. If you are unsure, check with them before changing the proposal.';
const PENDING = ['starting', 'waiting', 'saving'];

const text = (p) => [p.id, p.title, p.pi, ...(p.team || [])].join(' ').toLowerCase();

function Saf({ proposal }) {
  if (!proposal.safs) return null;
  return proposal.saf_ok ? <span className="saf ok" title="Approved, but not necessarily posted. Beamline staff post it before the experiment runs.">SAF approved</span> : <span className="saf">No approved SAF for SMI</span>;
}

// One proposal of the present login. Opening it reads the rest from the facility.
function Authorized({ number: id, active, title, request, waiting }) {
  const [open, setOpen] = useState(false), [more, setMore] = useState(null);
  const [notice, setNotice] = useState(''), [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!open || more) return;
    let current = true;
    request(`login-proposal?number=${id}`).then((r) => r.json()).then((found) => current && setMore(found),
      () => current && setNotice('The facility API did not answer.'));
    return () => { current = false; };
  }, [open, id]);
  async function use() {
    if (!window.confirm(`${REMINDER}\n\nSend new data to ${id}? Its users can read it.${waiting ? ` ${waiting} waiting ${waiting > 1 ? 'scans' : 'scan'} without a proposal of ${waiting > 1 ? 'their' : 'its'} own will go there too.` : ''}`)) return;
    setBusy(true);
    setNotice('Switching…');
    try {
      setNotice((await (await request('proposal', undefined, 'POST', { number: id })).json()).message);
    } catch (err) {
      setNotice(err.message);
    } finally {
      setBusy(false);
    }
  }
  const rows = more && [['Title', more.title], ['PI', more.pi], ['Team', more.team.join(', ')], ['Type', more.type],
    ['SAF', more.safs.length ? more.safs.map((s) => `${s.id} ${s.status}${s.here ? '' : ' (not for SMI)'}`).join(', ') : 'none'],
    ['Cycles', more.cycles.join(', ')], ['Data folder', more.folders[0]]].filter(([, value]) => value);
  return <li className={active ? 'active' : ''}>
    <button className="scan" aria-expanded={open} onClick={() => setOpen(!open)}><b>{id}</b> <span>{more?.title || title}</span></button>
    {active ? <strong>Active</strong> : <button disabled={busy} aria-label={`Use ${id}`} onClick={use}>Use</button>}
    {open && <div className="proposal-more">
      {rows ? <dl>{rows.map(([label, value]) => <React.Fragment key={label}><dt>{label}</dt><dd>{value}</dd></React.Fragment>)}</dl> : !notice && <small>Reading…</small>}
      {more && !more.saf_ok && <p className="saf">No approved SAF for SMI. Check with the user office before measuring.</p>}
      {more?.locked && <p className="saf">This proposal is locked at the facility.</p>}
    </div>}
    {notice && <small role="status">{notice}</small>}
  </li>;
}

// In the proposal drop-down: the proposals of this login to choose from, and a button that opens into the list of proposals, then the Microsoft sign-in.
// The sign-in itself happens on Microsoft's page; a login under way shows again when this is reopened.
export default function LoginPanel({ request, staff, waiting }) {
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
  useEffect(() => {
    if (status?.state !== 'done' || !seen) return;
    setPicked([]);
    setFind('');
    setOpen(false);
  }, [status?.state]);
  const authorized = [...new Set([...(status?.named || []), ...(status?.active ? [status.active] : [])])].map(number);
  const result = seen && !pending && ['done', 'failed', 'cancelled'].includes(status?.state) && <p role={status.state === 'failed' ? 'alert' : 'status'}
    className={`login-result ${status.state}`}>{status.message}{status.state === 'done' && status.active && '. The project name did not change; set it below.'}</p>;
  // Opened by the click itself, or the browser would block it; the address follows with the code.
  function signIn() {
    popup.current = window.open('about:blank', 'smi-login', 'popup,width=560,height=720');
    send({ proposals: picked }).then((sent) => !sent && popup.current?.close());
  }
  const list = (special ? choices?.commissioning : choices?.proposals) || [];
  const titles = useMemo(() => new Map([...(choices?.proposals || []), ...(choices?.commissioning || [])].map((p) => [p.id, p.title])), [choices]);
  const words = find.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = list.filter((p) => words.every((w) => text(p).includes(w)));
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
  return <section className="login-panel" aria-label="Data collection login">
    {status && !status.active && <p><b>Nobody is logged in, so data cannot be taken.</b></p>}
    {authorized.length > 0 && <>
      <p>Logged in: <b>{status.user || 'unknown'}</b>. Click a proposal for its details.</p>
      <ul className="login-named" aria-label="Proposals of this login">{authorized.map((id) => <Authorized key={id} number={id}
        active={id === number(status.active)} title={titles.get(id)} request={request} waiting={waiting} />)}</ul></>}
    <p className="saf-reminder">{REMINDER}</p>
    {result}
    {!open ? <button className="login-open" aria-expanded={false} onClick={() => setOpen(true)}>Log in to choose proposals…</button> : <>
    {status?.state === 'waiting' ? <div className="login-code" role="status">
      <p>Enter this code in the Microsoft window: <strong>{status.code}</strong>{' '}
        <button onClick={() => navigator.clipboard.writeText(status.code)}>Copy</button></p>
      <p>No window? <a href={status.url} target="_blank" rel="noreferrer">Open the sign-in page</a></p>
      <p>Check the name before you sign in: the browser may remember someone else. Start no scan until this is finished.</p>
      <button disabled={busy} onClick={() => send({ cancel: true })}>Cancel</button>
    </div> : pending ? <p role="status">{status.message}</p> : <>
      {staff && <label className="check"><input type="checkbox" checked={special} onChange={(e) => { setSpecial(e.target.checked); setPicked([]); }} />
        Commissioning (one proposal, on its own)</label>}
      <input type="search" aria-label="Find a proposal" placeholder="Find by number, title, PI or team" value={find} onChange={(e) => setFind(e.target.value)} />
      <ul className="login-list" aria-label="Proposals">{shown.map((p) => <li key={p.id}><label>
        <input type={special ? 'radio' : 'checkbox'} name="login-proposal" checked={picked.includes(p.id)} onChange={() => pick(p.id)} />
        <b>{p.id}</b> <span>{p.title}<small>{p.pi && `PI ${p.pi}`} <Saf proposal={p} /></small></span></label></li>)}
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
    </>}
  </section>;
}
