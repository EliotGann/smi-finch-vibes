import React, { useEffect, useRef, useState } from 'react';
import { copy, PURPOSES, signInWindow } from './signIn';

const popup = signInWindow('reading');

// The login that reads scans and results from Tiled. Taking data has a login of its own, in Control.
export default function ReadingLogin({ user, loading, challenge, job, start, cancel, logout }) {
  const [open, setOpen] = useState(false), [tried, setTried] = useState(false);
  const box = useRef(null);
  const signing = job?.label === 'Sign in', pending = signing && job.state === 'running';
  useEffect(() => {
    if (challenge) popup.show(challenge);
  }, [challenge]);
  useEffect(() => {
    if (!signing || pending) return;
    popup.close();
    if (job.state === 'complete') setOpen(false);
  }, [signing, pending, job?.state]);
  useEffect(() => {
    if (!open) return;
    const leave = (e) => {
      if (e.key === 'Escape' || (e.type === 'pointerdown' && !e.composedPath().includes(box.current))) setOpen(false);
    };
    document.addEventListener('keydown', leave);
    document.addEventListener('pointerdown', leave);
    return () => {
      document.removeEventListener('keydown', leave);
      document.removeEventListener('pointerdown', leave);
    };
  }, [open]);
  async function signIn() {
    setTried(true);
    popup.open();
    if (!(await start())) popup.close();
  }
  if (loading && !user) return null;
  return <div className="reading-login" ref={box}>
    <button className={user || pending ? '' : 'needed'} aria-expanded={open} onClick={() => setOpen(!open)}>
      {pending ? 'Signing in…' : user ? <>Reading data as <b>{user}</b></> : 'Log in to read data…'}</button>
    {open && <section aria-label={PURPOSES.reading.title}>
      <h2>{PURPOSES.reading.title}</h2>
      <p>{PURPOSES.reading.text} Taking data has its own login, in Control.</p>
      {pending ? <div className="login-code" role="status">
        <p>Continue in the sign-in window.</p>
        {challenge && <p>No window? Copy <strong>{challenge.code}</strong> <button onClick={() => copy(window, challenge.code)}>Copy</button> and{' '}
          <a href={challenge.url} target="_blank" rel="noreferrer">open the sign-in page</a>.</p>}
        <button onClick={cancel}>Cancel</button>
      </div> : <>
        {tried && signing && job.state === 'cancelled' && <p role="status" className="login-result cancelled">Cancelled.</p>}
        {tried && signing && job.error && <p role="alert" className="login-result failed">{job.error}</p>}
        {user ? <p>You see the scans that <b>{user}</b> may read. This computer remembers the login, so log out when you leave.</p>
          : <p>Sign in with your own BNL account to see the scans of your proposals.</p>}
        <div className="actions">
          {user ? <button disabled={job?.state === 'running'} onClick={() => { setTried(false); logout(); }}>Log out of data reading</button>
            : <button className="primary" disabled={job?.state === 'running'} onClick={signIn}>Log in…</button>}
          {job?.state === 'running' && <small>Wait for “{job.label}” to finish first.</small>}
        </div>
      </>}
    </section>}
  </div>;
}
