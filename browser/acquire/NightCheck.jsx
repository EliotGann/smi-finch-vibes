import React, { useState } from 'react';
import { request } from './app';

const mark = { ok: '✓', warn: '!', stop: '✗' };

// The dry run: everything Finch knows that could stop the night, in one list. It changes nothing.
export default function NightCheck({ label = 'Check the night' }) {
  const [found, setFound] = useState(null), [busy, setBusy] = useState(false), [problem, setProblem] = useState('');
  async function run() {
    setBusy(true);
    setProblem('');
    try {
      setFound(await (await request('night-check', undefined, 'POST', { action: 'check' })).json());
    } catch (err) {
      setProblem(err.message);
    } finally {
      setBusy(false);
    }
  }
  return <section className="night-check" aria-label="Check the night">
    <div className="actions"><button disabled={busy} onClick={run} title="Looks at the waiting queue, the shutter, the bars, the waits and the positions. Changes nothing">{found ? 'Check again' : label}</button>
      {found && <button className="quiet-link" onClick={() => setFound(null)}>Close</button>}</div>
    {problem && <p role="alert">{problem}</p>}
    {found && <>
      <p className={`headline ${found.green ? 'green' : 'red'}`} role="status"><b>{found.headline}</b>{found.ends ? ` Ends about ${new Date(found.ends * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false })} if nobody is slow.` : ''}</p>
      <ul className="lines">{found.lines.map((l, i) => <li key={i} className={l.level}><span aria-hidden="true">{mark[l.level]}</span> <b>{l.label}:</b> {l.text}</li>)}</ul>
    </>}
  </section>;
}
