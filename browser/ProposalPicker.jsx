import React, { useEffect, useRef, useState } from 'react';

const ROWS = 100;
const text = (p) => [p.id, p.title, p.pi, ...p.team].join(' ').toLowerCase();

// The proposals someone may read, with how many scans each has in the cycle. Counts arrive one by one.
// Typing a number always works, also while the list is still coming or cannot come.
export default function ProposalPicker({ listed, counts, done, loading, away, cycle, value, choose, refresh }) {
  const [open, setOpen] = useState(false), [find, setFind] = useState(''), [all, setAll] = useState(false);
  const [empty, setEmpty] = useState([]);
  const box = useRef(null), button = useRef(null);
  const proposals = listed?.proposals || [];
  const chosen = proposals.find((p) => p.session === value);
  useEffect(() => {
    if (!open) return;
    const leave = (e) => {
      if (e.type === 'pointerdown' ? !box.current.contains(e.target) : e.key === 'Escape') {
        setOpen(false);
        if (e.key) button.current.focus();
      }
    };
    document.addEventListener('keydown', leave);
    document.addEventListener('pointerdown', leave);
    return () => {
      document.removeEventListener('keydown', leave);
      document.removeEventListener('pointerdown', leave);
    };
  }, [open]);
  function toggle() {
    // Decided on opening: a row that went away later would move the others under the pointer.
    setEmpty(proposals.filter((p) => counts[p.session] === 0 && p.session !== value).map((p) => p.session));
    setAll(false);
    setFind('');
    setOpen(!open);
    if (!open) refresh();
  }
  function pick(session) {
    setOpen(false);
    button.current.focus();
    choose(session);
  }
  const words = find.toLowerCase().split(/\s+/).filter(Boolean);
  const matching = proposals.filter((p) => words.every((w) => text(p).includes(w)));
  const shown = matching.filter((p) => all || words.length || !empty.includes(p.session));
  const groups = [['Your proposals', shown.filter((p) => p.own)], ['Other SMI proposals (staff)', shown.slice(0, ROWS).filter((p) => !p.own)]];
  const typed = /^\d{6}$/.test(find.trim()) && !matching.length ? find.trim() : null;
  const n = (p) => counts[p.session];
  return <div className="proposal-picker" ref={box}>
    <button type="button" ref={button} aria-label="Filter proposal" aria-expanded={open} onClick={toggle}>
      {chosen ? <><b>{chosen.id}</b> {chosen.title}</> : value ? value.replace('pass-', '') : 'Choose a proposal…'}</button>
    {open && <section aria-label="Proposals to read">
      <input type="search" autoFocus aria-label="Find a proposal to read" placeholder={proposals.length ? 'Find by number, title, PI or team' : 'Type a six-digit proposal number'} value={find}
        onChange={(e) => setFind(e.target.value)}
        onKeyDown={(e) => {
          if (e.key !== 'Enter') return;
          e.preventDefault(); // it is inside the search form
          if (typed) pick(`pass-${typed}`);
          else if (words.length && matching.length === 1) pick(matching[0].session);
        }} />
      {typed && <button type="button" className="typed" onClick={() => pick(`pass-${typed}`)}>Show scans of {typed}</button>}
      {away && <p className="away">
        {listed?.failed ? 'Tiled took too long to list the proposals of this cycle. Type a proposal number instead.'
          : !cycle ? 'Type a proposal number, or choose a cycle to list its proposals.'
          : loading ? <><span className="working">Asking Tiled which proposals have scans…</span> This can take a minute. No need to wait: type a proposal number.</>
          : 'Listed from Tiled: only proposals with scans.'}
        <small>The NSLS-II proposal service cannot be reached from this computer, which is normal outside the lab. On an NSLS-II computer this list appears at once.</small></p>}
      <ul>
        {value && <li><button type="button" onClick={() => pick('')}>Any proposal</button></li>}
        {groups.map(([label, rows]) => rows.length > 0 && <React.Fragment key={label}>
          {listed.staff && <li className="group">{label}</li>}
          {rows.map((p) => <li key={p.session} className={n(p) === 0 ? 'none' : ''}>
            <button type="button" data-session={p.session} aria-pressed={p.session === value} onClick={() => pick(p.session)}>
              <b>{p.id}</b><span><span className="title" title={p.title}>{p.title || 'No title'}</span><small>{p.pi && `PI ${p.pi}`}{p.commissioning && ' · commissioning, all cycles'}</small></span>
              {cycle && <strong>{n(p) !== undefined ? n(p).toLocaleString('en-US') : done ? '?' : '…'}</strong>}</button></li>)}
        </React.Fragment>)}
        {!shown.length && !typed && (listed || !away) && !(away && (listed.failed || !cycle)) && <li className="group">{!listed ? 'Reading proposals…' : words.length ? 'Nothing matches. Type all six digits to open any proposal you may read.' : cycle ? 'None of your proposals has scans in this cycle.' : 'You are not on any SMI proposal.'}</li>}
      </ul>
      {shown.length > ROWS && !words.length && <small>Type to find one of all {shown.length}.</small>}
      {!words.length && !all && empty.length > 0 && <button type="button" className="more" onClick={() => setAll(true)}>
        Show {empty.length} without scans</button>}
      {!done && cycle && !away && <small role="status">Counting scans…</small>}
    </section>}
  </div>;
}
