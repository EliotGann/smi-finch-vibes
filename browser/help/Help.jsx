import React, { useEffect, useRef, useState } from 'react';
import { ErrorText, useData } from '../ui';
import { Calendar, Contacts, LoadSchedule } from './Calendar';
import { askHelp, useAsked } from './topic';

const hay = (...parts) => parts.flat().filter(Boolean).join(' ').toLowerCase();
const fits = (query, text) => query.toLowerCase().split(/\s+/).filter(Boolean).every((word) => text.includes(word));

// A line to type in a terminal.
function Command({ text }) {
  const [copied, setCopied] = useState('');
  async function copy() {
    try { await navigator.clipboard.writeText(text); setCopied('Copied'); } catch { setCopied('Select it and copy it by hand'); }
  }
  return <p className="help-command"><code>{text}</code> <button type="button" onClick={copy}>Copy</button> <small role="status">{copied}</small></p>;
}

function Walkthrough({ walk, forced, query }) {
  const [open, setOpen] = useState(false);
  const box = useRef(null);
  useEffect(() => {
    if (!forced) return;
    setOpen(true);
    box.current?.scrollIntoView({ block: 'start' });
  }, [forced]);
  return (
    <details ref={box} id={`help-${walk.id}`} className="walkthrough" open={open || Boolean(query)} onToggle={(e) => !query && setOpen(e.currentTarget.open)}>
      <summary>{walk.title}</summary>
      {walk.intro && <p>{walk.intro}</p>}
      <ol>
        {walk.steps.map((step, i) => (
          <li key={i}>
            <p>{step.text}</p>
            {step.command && <Command text={step.command} />}
            {step.picture && <img src={`/help-pictures/${step.picture}`} alt={step.alt || ''} loading="lazy" />}
          </li>
        ))}
      </ol>
    </details>
  );
}

function Word({ entry, picked }) {
  const box = useRef(null);
  useEffect(() => {
    if (picked) box.current?.scrollIntoView({ block: 'center' });
  }, [picked]);
  return (
    <div ref={box} className={picked ? 'word picked' : 'word'} id={`help-${entry.id}`}>
      <dt>{entry.term}</dt>
      {[].concat(entry.text).map((line) => <dd key={line}>{line}</dd>)}
    </div>
  );
}

export default function Help({ staff, proposal }) {
  const text = useData('help-text', {});
  const [reload, setReload] = useState(0);
  const schedule = useData('help-schedule', {}, reload, 60000);
  const [query, setQuery] = useState('');
  const asked = useAsked();
  const words = (text.result?.words || []).filter((w) => fits(query, hay(w.term, w.also, w.text)));
  const walks = (text.result?.walkthroughs || []).filter((w) => fits(query, hay(w.title, w.also, w.group, w.intro, w.steps.map((s) => s.text))));
  useEffect(() => {
    if (asked) setQuery('');
  }, [asked]);
  return (
    <div className="help">
      <div className="help-people">
        <h3>Who to ask</h3>
        <Contacts schedule={schedule.result} error={schedule.error} loading={schedule.loading && !schedule.result} staff={staff} proposal={proposal} />
        <section className="help-assistant">
          <h4>Nobody there? Ask the AI assistant</h4>
          <p>It explains, looks things up and helps with your analysis. In a terminal on this workstation:</p>
          <Command text="bla --gui opencode2" />
          <button type="button" className="quiet-link" onClick={() => askHelp('assistant')}>What it can do, and letting it see your data</button>
          <p><small>In danger, or if something may break: call people, not the assistant.</small></p>
        </section>
        {schedule.result?.state === 'within' && <Calendar schedule={schedule.result} />}
        {staff && <LoadSchedule done={() => setReload((n) => n + 1)} />}
      </div>
      <div className="help-text">
        <div className="help-search">
          <label>Search the help
            <input type="search" value={query} placeholder="a word, or what you want to do" onChange={(e) => setQuery(e.target.value)} />
          </label>
          {query && <span role="status">{walks.length + words.length ? `${walks.length} how-tos, ${words.length} words` : 'Nothing found. Ask beamline staff.'}</span>}
        </div>
        <ErrorText value={text.error} />
        {walks.length > 0 && <>
          <h3>How to…</h3>
          {walks.map((walk, i) => <React.Fragment key={walk.id}>
            {walk.group && walk.group !== walks[i - 1]?.group && <h4>{walk.group}</h4>}
            <Walkthrough walk={walk} forced={asked === walk.id} query={query} />
          </React.Fragment>)}
        </>}
        {words.length > 0 && <>
          <h3>Words</h3>
          <dl className="words">{words.map((entry) => <Word key={entry.id} entry={entry} picked={asked === entry.id} />)}</dl>
        </>}
      </div>
    </div>
  );
}
