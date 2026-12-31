import React, { useState } from 'react';
import { ErrorText, request } from '../ui';
import { HelpLink } from './topic';

const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const KINDS = {
  beamtime: 'Beam time',
  commissioning: 'Commissioning, staff only',
  development: 'Beamline development',
  maintenance: 'Maintenance',
  studies: 'Machine studies',
  interlock: 'Interlock tests',
  holiday: 'Holiday',
  other: '',
};

// Dates are plain calendar dates ("2027-01-20"); the server has already worked out the time zone.
const utc = (date) => new Date(`${date}T12:00:00Z`);
const iso = (day) => day.toISOString().slice(0, 10);
const shifted = (date, days) => iso(new Date(utc(date).getTime() + days * 864e5));
const weekStart = (date) => shifted(date, -((utc(date).getUTCDay() + 6) % 7));
export const dayName = (date) => `${WEEKDAYS[utc(date).getUTCDay()]} ${utc(date).getUTCDate()} ${MONTHS[utc(date).getUTCMonth()]}`;
const shortTime = (stamp) => `${dayName(stamp.slice(0, 10))} ${stamp.slice(11)}`;

const proposalText = (s) => [s.proposal, s.title].filter(Boolean).join(' · ');
const whatText = (s) => proposalText(s) || KINDS[s.kind];

export function Person({ person, prefix = '' }) {
  return (
    <p className="contact">
      {prefix}<strong>{person.name}</strong>
      {person.role && <span> · {person.role}</span>}
      {person.phone && <span> · {person.phone}</span>}
      {person.email && <span> · <a href={`mailto:${person.email}`}>{person.email}</a></span>}
    </p>
  );
}

function Now({ schedule, proposal }) {
  const segments = schedule.days.find((day) => day.date === schedule.today)?.segments || [];
  const at = segments.findIndex((s) => s.now);
  const present = segments[at];
  const who = present?.contact && schedule.contacts[present.contact];
  const wrong = proposal && /^\d{6}$/.test(present?.proposal || '') && !proposal.includes(present.proposal);
  return (
    <div className="today">
      <h3>Today, {dayName(schedule.today)}</h3>
      {!present && <p>Nothing is scheduled at this time.</p>}
      {present?.dark && <p className="dark-note">No beam for users now: {KINDS[present.kind].toLowerCase()}.</p>}
      {present && !present.dark && (who ? <Person person={who} prefix="Local contact: " /> : <p>No local contact is named in the schedule for this time.</p>)}
      {present && !present.dark && <p>Scheduled: <strong>{whatText(present)}</strong>{present.setup && ` · ${present.setup}`}
        {present.kind !== 'beamtime' && proposalText(present) && ` · ${KINDS[present.kind].toLowerCase()}`}</p>}
      {wrong && <p className="proposal-note" role="status">The schedule names proposal {present.proposal} for now, and new data go to {proposal}. If that is not what you want, click the proposal in the status bar.</p>}
      {at >= 0 && segments.slice(at + 1).map((s) => (
        <p key={s.from} className="later">From {s.from}: {s.dark ? `${KINDS[s.kind].toLowerCase()}, no beam` : [whatText(s), s.contact && schedule.contacts[s.contact]?.name].filter(Boolean).join(', ')}</p>
      ))}
      <small>The day runs from 08:00 to 08:00, {schedule.timezone.replace('_', ' ')} time; it is now {schedule.now.slice(11)} there.</small>
    </div>
  );
}

function Week({ days, schedule, title }) {
  return (
    <table className="help-week">
      <caption>{title}</caption>
      <thead><tr><th>Day</th><th>Local contact</th><th>Setup</th><th>Proposal</th></tr></thead>
      <tbody>
        {days.map((day) => (day.segments.length ? day.segments : [null]).map((s, i) => (
          <tr key={day.date + i} className={`kind-${s?.kind || 'none'} ${day.date === schedule.today ? 'today-row' : ''}`}>
            {i === 0 && <th scope="row" rowSpan={Math.max(1, day.segments.length)}>
              {dayName(day.date)}{day.date === schedule.today && <b className="today-badge"> today</b>}
              {day.notes.map((note) => <small key={note}>{note}</small>)}
            </th>}
            {!s ? <td colSpan="3">Nothing in the schedule</td>
              : s.dark ? <td colSpan="3"><strong>{KINDS[s.kind]}: no beam for users</strong>{(s.from !== '08:00' || s.to !== '08:00') && ` (${s.from} to ${s.to})`}</td>
              : <>
                <td>{s.contact ? schedule.contacts[s.contact]?.name : '—'}{(s.from !== '08:00' || s.to !== '08:00') && <small>{s.from} to {s.to}</small>}</td>
                <td>{s.setup}</td>
                <td>{whatText(s)}{s.kind !== 'beamtime' && proposalText(s) && <small>{KINDS[s.kind]}</small>}</td>
              </>}
          </tr>
        )))}
      </tbody>
    </table>
  );
}

export function Calendar({ schedule }) {
  const [whole, setWhole] = useState(false);
  const [shown, setShown] = useState(() => window.innerWidth >= 1350);
  const weeks = {};
  schedule.days.forEach((day) => (weeks[weekStart(day.date)] ||= []).push(day));
  const present = weekStart(schedule.today);
  const next = shifted(present, 7);
  const label = (start) => `Week of ${dayName(start)}`;
  return (
    <div className="calendar">
      <details open={shown} onToggle={(e) => setShown(e.currentTarget.open)}>
        <summary>This week and next week</summary>
        {[present, next].map((start, i) => weeks[start] && <Week key={start} days={weeks[start]} schedule={schedule} title={i ? `Next week: ${label(start)}` : `This week: ${label(start)}`} />)}
      </details>
      <details onToggle={(e) => setWhole(e.currentTarget.open)}>
        <summary>Show the whole cycle {schedule.cycle}</summary>
        {whole && Object.entries(weeks).map(([start, days]) => <Week key={start} days={days} schedule={schedule} title={label(start)} />)}
      </details>
      {schedule.note && <small>{schedule.note}</small>}
      <small>What the codes mean (GU, RA, BDT, OPLS, CDSAXS, hard, tender)<HelpLink id="calendar-codes" title="What the codes of the calendar mean" /></small>
    </div>
  );
}

export function Contacts({ schedule, error, loading, staff, proposal }) {
  if (error) return <div className="contacts"><p>Ask beamline staff.</p><ErrorText value={error} /></div>;
  if (!schedule) return <div className="contacts"><p>{loading ? 'Looking for the schedule…' : 'Ask beamline staff.'}</p></div>;
  if (schedule.state === 'unavailable') return (
    <div className="contacts"><p>Ask beamline staff.</p><p>There is no calendar here: {schedule.reason}</p></div>
  );
  if (schedule.state === 'none') return (
    <div className="contacts"><p>Ask beamline staff.</p>
      <p>No schedule has been loaded, so there is no calendar.{staff ? ' Load one below.' : ' Staff load it in the Control window.'}</p></div>
  );
  const within = schedule.state === 'within';
  const present = schedule.days.find((day) => day.date === schedule.today)?.segments.find((s) => s.now), onDuty = schedule.contacts[present?.contact]?.name;
  return (
    <div className="contacts">
      {within ? <Now schedule={schedule} proposal={proposal} /> : (
        <p className="outside">The schedule loaded is for cycle {schedule.cycle}, {shortTime(schedule.first)} to {shortTime(schedule.last)}.
          {schedule.state === 'before' ? ' It has not begun' : ' It is over'}, so no local contact of the day is known. Ask:</p>
      )}
      {schedule.standing.filter((person) => person.name !== onDuty).map((person) => <Person key={person.name} person={person} prefix={within ? 'Backup: ' : ''} />)}
      <small>Schedule for cycle {schedule.cycle}, loaded {schedule.loaded}.</small>
    </div>
  );
}

function Summary({ found }) {
  return (
    <dl className="schedule-summary">
      <dt>Cycle</dt><dd>{found.cycle}, from {shortTime(found.first)} to {shortTime(found.last)}</dd>
      <dt>Periods</dt><dd>{found.periods}; days: {Object.entries(found.days_by_kind).map(([kind, days]) => `${KINDS[kind] || kind} ${days}`).join(', ')}</dd>
      <dt>Always shown</dt><dd>{found.standing.join(', ') || 'nobody'}</dd>
      <dt>Contacts of days</dt><dd>{found.contacts_of_days.join(', ') || 'nobody'}; {found.proposals.length} proposals</dd>
      <dt>Replaces</dt><dd>{found.replaces ? `the schedule for cycle ${found.replaces.cycle}, loaded ${found.replaces.saved}` : 'nothing: no schedule is loaded now'}</dd>
    </dl>
  );
}

export function LoadSchedule({ done }) {
  const [text, setText] = useState(''),
    [found, setFound] = useState(null),
    [confirm, setConfirm] = useState(''),
    [error, setError] = useState(''),
    [message, setMessage] = useState('');
  function edit(value) {
    setText(value);
    setFound(null);
    setConfirm('');
    setMessage('');
  }
  async function check() {
    setError('');
    try {
      setFound(await request('help-schedule-preview', { text }));
    } catch (e) {
      setFound(null);
      setError(e.message);
    }
  }
  async function load() {
    setError('');
    try {
      const { loaded } = await request('help-schedule-load', { text, confirm });
      setText('');
      setFound(null);
      setConfirm('');
      setMessage(`Loaded the schedule for cycle ${loaded}.`);
      done();
    } catch (e) {
      setError(e.message);
    }
  }
  return (
    <details className="load-schedule">
      <summary>Load the schedule for a cycle (staff)</summary>
      <p>One file per cycle, in the format described in the Finch README. It is kept in the beamline's Redis, not in the repository.</p>
      <label>File <input type="file" accept=".json,application/json" onChange={async (e) => e.target.files[0] && edit(await e.target.files[0].text())} /></label>
      <label>Or paste it here
        <textarea aria-label="Schedule file" rows="6" spellCheck="false" value={text} onChange={(e) => edit(e.target.value)} />
      </label>
      <div className="actions"><button type="button" disabled={!text.trim()} onClick={check}>Check the file</button></div>
      <ErrorText value={error} />
      {message && <p role="status">{message}</p>}
      {found && <>
        <Summary found={found} />
        <div className="actions">
          <label>Type the cycle, {found.cycle}, to load it
            <input aria-label="Cycle to confirm" value={confirm} onChange={(e) => setConfirm(e.target.value.trim())} />
          </label>
          <button type="button" disabled={confirm !== found.cycle} onClick={load}>Load the schedule for {found.cycle}</button>
        </div>
      </>}
    </details>
  );
}
