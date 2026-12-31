import React, { useEffect, useState } from 'react';
import { request, usePoll } from './app';
import { when } from './setupLogic';

// Asked after somebody says that another bar is on the stage, when the exchanger did not bring it: the SmarActs can lose their position then.
export function HomingAsk() {
  const [open, setOpen] = useState(false), [problem, setProblem] = useState('');
  useEffect(() => {
    const ask = async () => {
      setProblem('');
      try { // the exchanger knows which bar it has put there: then what somebody clicked is not what counts, and nothing is asked
        const seen = await (await request('exchanger-state')).json();
        if (seen.configured && seen.slot > 0 && !seen.exchange) {
          await new Promise((done) => setTimeout(done, 1700));
          const again = await (await request('exchanger-state')).json();
          if (again.slot > 0 && again.on_stage?.told) return;
        }
      } catch (err) { /* ask anyway */ }
      setOpen(true);
    };
    window.addEventListener('smi:ask-homed', ask);
    return () => window.removeEventListener('smi:ask-homed', ask);
  }, []);
  async function answer(done) {
    try {
      await request('exchanger', undefined, 'POST', { action: 'homed', done });
      setOpen(false);
    } catch (err) {
      setProblem(err.message);
    }
  }
  if (!open) return null;
  return <div className="homing-ask" role="alertdialog" aria-label="Were the SmarActs homed?">
    <div>
      <h3>Were the SmarActs homed after loading?</h3>
      <p>They can lose their position when a bar is loaded by hand, and then all saved positions and alignments are off.</p>
      <div className="setup-row"><button className="primary" onClick={() => answer(true)}>Yes, homed</button><button onClick={() => answer(false)}>Not yet</button></div>
      {problem && <p role="alert" className="why bad">{problem}</p>}
    </div></div>;
}

// A calm reminder until somebody says that it was done. It never blocks anything.
export function HomingReminder({ bookmarks }) {
  const [problem, setProblem] = useState(''), homing = bookmarks?.homing;
  if (!homing?.pending) return null;
  return <p className="homing-reminder" role="status">The SmarActs were not homed after a bar was loaded by hand ({homing.by}, {when(homing.at)}). Saved positions and alignments may be off.{' '}
    <button onClick={() => request('exchanger', undefined, 'POST', { action: 'homed', done: true }).then(() => bookmarks.refresh?.(), (err) => setProblem(err.message))}>Yes, they were homed</button>
    {problem && <em> {problem}</em>}</p>;
}

// The one statement about what is on the stage, where the exchanger and what somebody said do not fit, or nobody knows.
export function StageNote() {
  const [status] = usePoll('beamline-status', 2000), stage = status?.exchange?.on_stage;
  if (!status?.exchange?.configured || !stage || !(stage.told || ['hand', 'claimed', 'unknown', 'nameless'].includes(stage.kind))) return null;
  return <p className="homing-reminder" role="status">{stage.told ? `${stage.told} ` : ''}{stage.text}</p>;
}
