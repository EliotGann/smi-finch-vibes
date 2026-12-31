import React, { useEffect, useMemo, useRef, useState } from 'react';
import { HolderOptions, putOnStage } from './Bookmarks';
import BarPhoto from './BarPhoto';
import ImportSamples from './ImportSamples';
import SpreadBars from './SpreadBars';
import DoneOverview from './DoneOverview';
import { BarTurn, Fallen } from './BarMany';
import { useMany } from './useMany';
import { BarOwner, OursSwitch } from './OursSwitch';
import { askOthers, foreign, sameOwner, useOurs } from './owner';
import { useData } from '../ui';
import Realign from './Realign';
import SampleEditor from './SampleEditor';
import { hasPosition, looksLike, lookedAt, positionState, version, poseOf } from './sampleData';
import { markedOnPhoto } from './usePhoto';
import { swapPositions } from './swap';

const LOOSE = 'loose', ALL = 'all', NEW = 'new', STEP = 200;

function HolderCard({ holder, samples, mounted, count, open, toggle, put, act, bookmarks, many }) {
  const mine = useOurs();
  const [over, setOver] = useState(false), [name, setName] = useState(null);
  const placed = samples.filter(hasPosition).length, onStage = holder.id === mounted;
  function shift(i, by) {
    const ids = [...holder.sample_ids];
    [ids[i], ids[i + by]] = [ids[i + by], ids[i]];
    act(() => bookmarks.edit({ op: 'order', holder_id: holder.id, sample_ids: ids }));
  }
  return <li className={`holder-card ${over ? 'over' : ''} ${onStage ? 'on-stage' : ''}`} aria-label={`Holder ${holder.name}`}
    onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
    onDrop={(e) => { e.preventDefault(); setOver(false); put(holder.id); }}>
    <div className="holder-head">
      <button className="scan" aria-expanded={open} onClick={toggle}><b>{open ? '▾' : '▸'} {holder.name}</b></button>
      <span>{samples.length ? `${placed} of ${samples.length} placed${placed ? ` (${looksLike(lookedAt(samples)) || 'none looked at'})` : ''}${samples.some((x) => x.aligned?.ok) ? `, ${samples.filter((x) => x.aligned?.ok).length} aligned` : ''}` : 'Empty'}</span>
      {holder.place && <small>place {holder.place}</small>}
      {holder.owner && <small className={foreign({ md: { owner: holder.owner } }, mine.name) ? 'other-proposal' : ''}>{holder.owner}</small>}
      {onStage && <strong>On the stage</strong>}
      {count > 0 && <button className="put" onClick={() => put(holder.id)}>Put {count} here</button>}
    </div>
    {open && <>
      <ol>{samples.map((s, i) => <li key={s.id}>
        <span className={`placed ${hasPosition(s) ? (positionState(s) === 'seen' ? 'yes' : 'maybe') : ''}`} title={{ 'worked out': 'Worked out, not looked at', 'taken over': 'Taken over from the others without a look', seen: 'Seen on the camera', none: 'Needs a position' }[positionState(s)]}>{hasPosition(s) ? (positionState(s) === 'seen' ? '●' : '◐') : '○'}</span>
        <span className="name">{s.name}{s.md.gone && <small className="fell"> fell off</small>}</span>
        <Fallen sample={s} many={many} act={act} />
        <button aria-label={`Move ${s.name} up`} title="Earlier in the order of measuring. Positions stay with their samples." disabled={!i} onClick={() => shift(i, -1)}>↑</button>
        <button aria-label={`Move ${s.name} down`} title="Later in the order of measuring. Positions stay with their samples." disabled={i === samples.length - 1} onClick={() => shift(i, 1)}>↓</button>
        <button aria-label={`Take ${s.name} off`} title={`Take ${s.name} off this holder. It stays in the list.`} onClick={() => put(null, [s])}>×</button>
      </li>)}</ol>
      <div className="actions">
        {!onStage && <button onClick={() => act(() => putOnStage(bookmarks, holder))}>This is on the stage…</button>}
        <BarTurn holder={holder} samples={samples} many={many} act={act} />
        <BarOwner holder={holder} many={many} act={act} />
        <Realign holder={holder} samples={samples} edit={bookmarks.edit} act={act} />
        {name === null ? <button onClick={() => setName(holder.name)}>Rename</button> : <form onSubmit={(e) => {
          e.preventDefault();
          act(() => bookmarks.edit({ op: 'rename_holder', holder_id: holder.id, name })).then(() => setName(null));
        }}><input aria-label={`New name of ${holder.name}`} value={name} maxLength={128} onChange={(e) => setName(e.target.value)} /><button disabled={!name.trim()}>Save</button></form>}
        {!samples.length && <button onClick={() => window.confirm(`Delete the empty holder ${holder.name}?`)
          && act(() => bookmarks.edit({ op: 'remove_holder', holder_id: holder.id }))}>Delete</button>}
      </div>
    </>}
  </li>;
}

// The list of all samples on the left, the holders they go on to the right.
// What usually comes next, so that nobody has to know the order of the pages.
const placedCount = (samples, holder) => samples.filter((s) => s.holder_id === holder && hasPosition(s) && !s.md.gone).length;
function NextStep({ bookmarks, holders, measure, camera, act }) {
  const { samples = [], mounted, marked, setMarked } = bookmarks, bar = holders.find((h) => h.id === mounted);
  const list = samples.filter((s) => s.holder_id === mounted), placed = list.filter(hasPosition), unsure = placed.filter((s) => positionState(s) !== 'seen');
  const filled = holders.filter((h) => h.sample_ids.length);
  if (!samples.length || (!bar && !filled.length)) return null;
  const kept = holders.filter((h) => h.place && samples.some((s) => s.holder_id === h.id && hasPosition(s) && !s.md.gone)).sort((a, b) => a.place - b.place);
  const everything = kept.length > 1 && bar ? samples.filter((s) => kept.some((h) => h.id === s.holder_id) && hasPosition(s) && !s.md.gone && !bookmarks.fates?.[s.id]) : [];
  const wide = everything.length > placedCount(samples, mounted) ? <button onClick={() => measure([...kept].sort((a, b) => (b.id === mounted) - (a.id === mounted)).flatMap((h) => everything.filter((s) => s.holder_id === h.id)))}>Measure all {everything.length} in the exchanger…</button> : null;
  if (!bar && kept.length) {
    const ready = samples.filter((s) => kept.some((h) => h.id === s.holder_id) && hasPosition(s) && !s.md.gone && !bookmarks.fates?.[s.id]);
    if (ready.length) return <p className="next-step"><b>Next:</b> {kept.length === 1 ? kept[0].name : `${kept.length} bars`} with positions {kept.length === 1 ? 'is' : 'are'} in the exchanger.<button className="primary" onClick={() => measure(kept.flatMap((h) => ready.filter((s) => s.holder_id === h.id)))}>Measure the {ready.length} samples…</button></p>;
  }
  if (!bar) return <p className="next-step"><b>Next:</b> which one is on the stage?{filled.slice(0, 4).map((h) => <button key={h.id} className="primary" onClick={() => act(() => putOnStage(bookmarks, h))}>{h.name}</button>)}</p>;
  const waits = (h) => samples.some((s) => s.holder_id === h.id && bookmarks.fates?.[s.id]?.word === 'waiting'), then = !waits(bar) && holders.find((h) => h.id !== mounted && waits(h));
  if (then) return <p className="next-step"><b>Next:</b> {then.name} waits in the queue. Put it on the stage.<button className="primary" onClick={() => act(() => putOnStage(bookmarks, then))}>{then.name} is there now</button></p>;
  if (!list.length) return <p className="next-step"><b>Next:</b> {bar.name} is on the stage and has no samples yet. Choose samples below and put them on it.</p>;
  if (placed.length < list.length) {
    const photo = markedOnPhoto(bookmarks.photo, list, hasPosition), missing = list.length - placed.length;
    if (photo) return <p className="next-step"><b>Next:</b> {missing} of {list.length} on {bar.name} have no position yet. {photo === missing ? 'All of them are' : `${photo} ${photo === 1 ? 'is' : 'are'}`} marked on its photo: find the bar on the camera next.
      <button className="primary" onClick={() => camera('find')}>Find the bar on the camera</button><button onClick={() => camera('place')}>Place them one by one</button></p>;
    return <p className="next-step"><b>Next:</b> {missing} of {list.length} on {bar.name} have no position.<button className="primary" onClick={() => camera('place')}>Place them on the camera</button></p>;
  }
  if (unsure.length) return <p className="next-step"><b>Next:</b> {unsure.length} of {placed.length} positions on {bar.name} were never looked at.<button className="primary" onClick={() => camera('check')}>Check on the camera</button><button onClick={() => measure(placed)}>Measure without looking…</button>{wide}</p>;
  const left = placed.filter((s) => !bookmarks.fates?.[s.id] && !s.md.gone);
  if (!left.length) return null;
  return <p className="next-step"><b>Next:</b> {left.length === list.length ? `all ${list.length}` : `${left.length} more`} on {bar.name} are placed.<button className="primary" onClick={() => measure(left)}>Measure them…</button>{wide}</p>;
}

export default function Samples({ bookmarks, request, enabled, measure, camera }) {
  const { samples = [], holders = [], mounted, proposal, edit } = bookmarks;
  const ours = useOurs();
  const [everyone, setEveryone] = useState(false), [show, setShow] = useState(ALL), [filter, setFilter] = useState('');
  const [picked, setPicked] = useState(() => new Set()), [limit, setLimit] = useState(STEP);
  const [importing, setImporting] = useState(false), [photo, setPhoto] = useState(false), [editing, setEditing] = useState(null), [open, setOpen] = useState(null);
  const [spreading, setSpreading] = useState(false), [showDone, setShowDone] = useState(false), [spreadSoon, setSpreadSoon] = useState(false), many = useMany(request, bookmarks);
  const [newName, setNewName] = useState(''), [newHolder, setNewHolder] = useState('');
  const [notice, setNotice] = useState(''), [problem, setProblem] = useState('');
  const anchor = useRef(null);
  const mineOnly = ours.only && Boolean(ours.name);
  const own = useMemo(() => (everyone ? samples : samples.filter((s) => (s.md.proposal || null) === (proposal || null))).filter((s) => !(mineOnly && foreign(s, ours.name))), [samples, everyone, proposal, mineOnly, ours.name]);
  const ownHolders = (everyone ? holders : holders.filter((h) => (h.proposal || null) === (proposal || null) || h.id === mounted
    || own.some((s) => s.holder_id === h.id))).filter((h) => !(mineOnly && ((h.owner && !sameOwner(h.owner, ours.name)) || (h.sample_ids.length && !own.some((s) => s.holder_id === h.id)))));
  const text = useMemo(() => new Map(own.map((s) => [s.id,
    [s.name, s.holder, s.md.owner, s.md.notes, s.md.project_name, s.md.proposal, ...Object.values(s.md.columns || {})].join(' ').toLowerCase()])), [own]);
  // Counted in the catalog, so only with a reading login. A sample measured before it was listed is not known here.
  const measured = useData(proposal ? 'measured' : null, { session: proposal }, 0, 60000), scans = measured.result;
  const words = filter.toLowerCase().split(/\s+/).filter(Boolean);
  const rows = own.filter((s) => (show === ALL || (show === LOOSE ? !s.holder_id : show === NEW ? !scans?.[s.id] : s.holder_id === show)) && words.every((w) => text.get(s.id).includes(w)));
  const chosen = rows.filter((s) => picked.has(s.id));
  const coarse = new Set(rows.filter(hasPosition).map((s) => poseOf(s).stage_x)).size > 1;
  const columns = useMemo(() => [...new Set(own.flatMap((s) => Object.keys(s.md.columns || {})))].slice(0, 30), [own]);
  const hasProject = rows.some((s) => s.md.project_name), hasNotes = rows.some((s) => s.md.notes);
  const loose = own.filter((s) => !s.holder_id).length;
  useEffect(() => {
    if (spreadSoon) {
      setSpreadSoon(false);
      if (loose) setSpreading(true);
    }
  }, [spreadSoon, loose]);

  async function act(run, done = '') {
    setProblem('');
    setNotice('');
    try {
      await run();
      setNotice(done);
    } catch (err) {
      setProblem(err.message);
    }
  }
  function pick(event, s, i) {
    const next = new Set(picked), from = rows.findIndex((r) => r.id === anchor.current);
    const add = !picked.has(s.id);
    const range = event.shiftKey && from >= 0 ? rows.slice(Math.min(from, i), Math.max(from, i) + 1) : [s];
    range.forEach((r) => (add || event.shiftKey ? next.add(r.id) : next.delete(r.id)));
    anchor.current = s.id;
    setPicked(next);
  }
  function put(holderId, list = chosen) {
    const moving = list.filter((s) => s.holder_id !== holderId), placed = moving.filter(hasPosition).length;
    if (!moving.length) return;
    if (!askOthers(moving, `${moving.length === 1 ? moving[0].name : `${moving.length} samples`} would be ${holderId ? 'moved' : 'taken off their bar'}.`)) return;
    const holder = holders.find((h) => h.id === holderId)?.name;
    const taken = moving.filter((s) => s.holder_id);
    if (holder && taken.length && !placed && !window.confirm(`${taken.length === 1 ? `${taken[0].name} is` : `${taken.length} of these samples are`} on `
      + `${[...new Set(taken.map((s) => s.holder))].join(' and ')} now. Move ${taken.length === 1 ? 'it' : 'them'} to ${holder}?`)) return;
    if (placed && !window.confirm(`${placed === 1 ? 'One of these samples has a saved position' : `${placed} of these samples have saved positions`}. `
      + `${holder ? `Moving to ${holder}` : 'Taking them off'} clears that, and they need placing again. The old position is kept in the sample's history.`)) return;
    act(async () => {
      await edit({ op: 'assign', samples: moving.map(version), holder_id: holderId });
      setPicked(new Set());
    }, `${moving.length} ${moving.length === 1 ? 'sample' : 'samples'} ${holder ? `put on ${holder}` : 'taken off'}.`);
  }
  const hiddenCount = samples.length - own.length;
  return <div className="samples-page">
    <fieldset className="samples-tools" disabled={!enabled}>
      <button aria-expanded={importing} onClick={() => { setImporting(!importing); setPhoto(false); }}>Import a spreadsheet…</button>
      <button aria-expanded={spreading} disabled={!loose} title={loose ? 'Deals the samples that are on no bar out over new bars' : 'Every sample is on a bar already'} onClick={() => setSpreading(!spreading)}>Spread over bars…</button>
      <button aria-expanded={showDone} disabled={!own.length} title={own.length ? 'Which samples are done, failed, waiting or never planned, on every bar' : 'There are no samples yet'} onClick={() => setShowDone(!showDone)}>What is done…</button>
      <button aria-expanded={photo} title="Click the samples on a photo of a bar, before it is loaded. At the beamline two clicks turn that into positions." onClick={() => { setPhoto(!photo); setImporting(false); }}>Samples from a photo…</button>
      <form onSubmit={(e) => {
        e.preventDefault();
        act(async () => {
          await edit({ op: 'add', name: newName, holder_id: null });
          setNewName('');
        }, `Added ${newName}.`);
      }}><input aria-label="Name of a new sample" placeholder="New sample" value={newName} maxLength={128} onChange={(e) => setNewName(e.target.value)} />
        <button disabled={!newName.trim()}>Add</button></form>
      {!enabled && <small>Look only. Start Finch with --bookmarks to change samples.</small>}
    </fieldset>
    <OursSwitch />
    {importing && <ImportSamples request={request} edit={edit} proposal={proposal} holders={bookmarks.holders} mounted={bookmarks.mounted} close={() => setImporting(false)}
      done={(message, others) => { if (others) setEveryone(true); setImporting(false); setNotice(message); setShow(ALL); setSpreadSoon(true); }} />}
    {spreading && <SpreadBars samples={own} chosen={chosen} columns={columns} many={many} close={() => setSpreading(false)} done={setNotice} />}
    {showDone && <DoneOverview samples={own} holders={ownHolders} fates={bookmarks.fates} scans={scans} measure={measure} close={() => setShowDone(false)} />}
    {photo && <BarPhoto request={request} bookmarks={bookmarks} enabled={enabled} close={() => setPhoto(false)} />}
    {(problem || bookmarks.error) && <p role="alert">{problem || bookmarks.error}</p>}
    <output role="status">{notice}</output>
    {enabled && !importing && !photo && <NextStep {...{ bookmarks, measure, camera, act }} holders={ownHolders} />}
    <div className="samples-columns">
      <section aria-label="All samples">
        <div className="actions">
          <input type="search" aria-label="Find samples" placeholder="Find by name, details or any column" value={filter}
            onChange={(e) => { setFilter(e.target.value); setLimit(STEP); }} />
          <select aria-label="Show samples" value={show} onChange={(e) => { setShow(e.target.value); setLimit(STEP); }}>
            <option value={ALL}>All samples ({own.length})</option>
            <option value={LOOSE}>Not on a holder ({loose})</option>
            {scans && <option value={NEW}>Not measured yet ({own.filter((s) => !scans[s.id]).length})</option>}
            {ownHolders.map((h) => <option key={h.id} value={h.id}>On {h.name}</option>)}
          </select>
          <label className="check"><input type="checkbox" checked={everyone} onChange={(e) => setEveryone(e.target.checked)} />
            All proposals{!everyone && hiddenCount > 0 && ` (${hiddenCount} more)`}</label>
        </div>
        <div className="actions picked" role="group" aria-label="Chosen samples">
          <button onClick={() => (chosen.length === rows.length || askOthers(rows, `Choose all ${rows.length}?`)) && setPicked(new Set(chosen.length === rows.length ? [] : rows.map((s) => s.id)))} disabled={!rows.length}>
            {rows.length && chosen.length === rows.length ? 'Choose none' : `Choose all ${rows.length}`}</button>
          <b>{chosen.length} chosen</b>
          {chosen.length > 0 && measure && <button className="primary" onClick={() => measure(chosen)}>Measure {chosen.length === 1 ? 'it' : `these ${chosen.length}`}…</button>}
          {chosen.length > 0 && enabled && <>
            <select aria-label="Put chosen samples on" value="" onChange={(e) => put(e.target.value)}>
              <option value="">Put on…</option><HolderOptions holders={ownHolders} proposal={proposal} /></select>
            {chosen.some((s) => s.holder_id) && <button onClick={() => put(null)}>Take off holder</button>}
            {chosen.some((s) => s.aligned) && <button title="Their stored alignment no longer counts" onClick={() => act(() => edit({ op: 'realign', samples: chosen.map((s) => s.id) }), 'They count as not aligned.')}>Need new alignment</button>}
            {chosen.length === 2 && <button onClick={() => swapPositions(chosen, act, edit)}>Swap positions…</button>}
            <button onClick={() => askOthers(chosen, `Delete ${chosen.length} ${chosen.length === 1 ? 'sample' : 'samples'}? They disappear for everyone.`) && window.confirm(`Delete ${chosen.length} ${chosen.length === 1 ? 'sample' : 'samples'}? They disappear for everyone.`)
              && act(async () => {
                await edit({ op: 'remove', samples: chosen.map(version) });
                setPicked(new Set());
              }, 'Deleted.')}>Delete</button>
          </>}
          <small>Click rows to choose; Shift+click for a range. Drag them to a holder, or use its button.</small>
        </div>
        {editing && samples.some((s) => s.id === editing) && <SampleEditor key={editing} sample={samples.find((s) => s.id === editing)} edit={edit} close={() => setEditing(null)} />}
        <div className="sample-table"><table>
          <thead><tr><th>Sample</th><th title="The bar or holder that carries the sample">Holder</th>{rows.some((s) => s.md.owner) && <th title="Whose sample it is: a group or a person">Whose</th>}<th title="Saved: the stage position that brings this sample into the beam">Position</th><th title={scans ? 'Scans that carry this sample' : 'Log in to read data, in the Analysis window'}>Measured</th>{hasProject && <th>Project</th>}{everyone && <th>Proposal</th>}{hasNotes && <th>Details</th>}{columns.map((c) => <th key={c}>{c}</th>)}<th /></tr></thead>
          <tbody>{rows.slice(0, limit).map((s, i) => <tr key={s.id} aria-selected={picked.has(s.id)} draggable={enabled && picked.has(s.id)}
            onMouseDown={(e) => e.shiftKey && e.preventDefault()} onClick={(e) => pick(e, s, i)}>
            <td><input type="checkbox" aria-label={`Choose ${s.name}`} checked={picked.has(s.id)} onChange={() => {}} /> <b>{s.name}</b></td>
            <td>{s.holder || '—'}</td>{rows.some((x) => x.md.owner) && <td className={foreign(s, ours.name) ? 'other-proposal' : ''}>{s.md.owner || '—'}</td>}<td title={hasPosition(s) ? 'Fine stage X, Y in µm, and X of the coarse stage in mm where it differs' : ''}>{hasPosition(s) ? <>{{ 'worked out': 'Worked out, not looked at', 'taken over': 'Taken over, not looked at', seen: 'Seen' }[positionState(s)]} <small>{poseOf(s).piezo_x.toFixed(0)}, {poseOf(s).piezo_y.toFixed(0)}{coarse && Number.isFinite(poseOf(s).stage_x) && ` · coarse ${poseOf(s).stage_x.toFixed(1)}`}{s.aligned && (s.aligned.ok ? ` · aligned ${Number(s.aligned.axes?.piezo_th ?? 0).toFixed(3)}°` : '')}</small>{s.aligned && !s.aligned.ok && <small className="other-proposal" title={s.aligned.problem}> could not be aligned</small>}</> : '—'}</td><td>{s.md.gone ? 'fell off' : bookmarks.fates?.[s.id] ? bookmarks.fates[s.id].word : !scans ? '?' : scans[s.id] ? `${scans[s.id]} ${scans[s.id] === 1 ? 'scan' : 'scans'}` : '—'}</td>{hasProject && <td>{s.md.project_name}</td>}{everyone && <td>{s.md.proposal || '—'}</td>}{hasNotes && <td>{s.md.notes}</td>}
            {columns.map((c) => <td key={c}>{s.md.columns?.[c] === undefined ? '' : String(s.md.columns[c])}</td>)}
            <td><button disabled={!enabled} aria-label={`Edit ${s.name}`} onClick={(e) => { e.stopPropagation(); setEditing(s.id); }}>Edit</button></td>
          </tr>)}</tbody>
        </table></div>
        {!rows.length && <p>{own.length ? 'No samples match.' : `No samples for ${proposal || 'this proposal'} yet. Import a spreadsheet, or add them one at a time.`}</p>}
        {rows.length > limit && <button onClick={() => setLimit(limit + STEP)}>Show more ({rows.length - limit} left)</button>}
      </section>
      <section aria-label="Holders">
        <form className="actions" onSubmit={(e) => {
          e.preventDefault();
          act(async () => {
            await edit({ op: 'holder', name: newHolder });
            setNewHolder('');
          });
        }}><b>Bars and holders</b><input aria-label="Name of a new holder" placeholder="New bar or holder" value={newHolder} maxLength={128} onChange={(e) => setNewHolder(e.target.value)} />
          <button disabled={!enabled || !newHolder.trim()}>Add holder</button></form>
        <ul className="holder-cards">{ownHolders.map((h) => <HolderCard key={h.id} holder={h} mounted={mounted} act={act} put={put} bookmarks={bookmarks} many={many}
          count={enabled ? chosen.filter((s) => s.holder_id !== h.id).length : 0} samples={samples.filter((s) => s.holder_id === h.id)}
          open={open === h.id} toggle={() => setOpen(open === h.id ? null : h.id)} />)}</ul>
        {!ownHolders.length && <p>No holders yet.</p>}
      </section>
    </div>
  </div>;
}
