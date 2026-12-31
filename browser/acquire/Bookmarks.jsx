import React, { useState } from 'react';
import SampleEditor from './SampleEditor';
import SampleRuns from './SampleRuns';
import ShiftBar from './BarTools';
import { TurnBar } from './BarMany';
import Realign from './Realign';
import { FillBar } from './FillBar';
import { swapPositions } from './swap';
import { elsewhere, hasPosition, huberMoved, poseOf, version } from './sampleData';

export function recallBlocker(state, sample, mounted) {
  if (!state?.bookmarks_enabled || !state.bookmark_goto_max_um)
    return 'Start Finch with --bookmarks to go to samples.';
  if (!state.connected || !state.idle || ['sending', 'accepted', 'unknown'].includes(state.command?.state))
    return state.idle_blocker || 'Waiting for an idle, connected worker.';
  if (!state.capabilities?.plans.includes('load_sample')) return 'The worker does not offer load_sample.';
  if (sample.holder_id !== mounted) return 'Its holder is not on the stage.';
  if (!hasPosition(sample) || !Number.isFinite(poseOf(sample).piezo_z)) return 'It has no position yet.';
  return '';
}

export function HolderOptions({ holders, proposal }) {
  const own = holders.filter((h) => h.proposal === proposal), others = holders.filter((h) => h.proposal !== proposal);
  const options = (list) => list.map((h) => <option key={h.id} value={h.id}>{h.name} ({h.sample_ids.length})</option>);
  return <>{options(own)}{others.length > 0 && <optgroup label="Other proposals">{options(others)}</optgroup>}</>;
}

// Only one holder can be on the stage, so choosing one here is a statement about the real one.
export async function putOnStage(bookmarks, holder) {
  const left = bookmarks.queued ? `\n\n${bookmarks.queued} ${bookmarks.queued === 1 ? 'sample' : 'samples'} of the present one still wait in the queue. The queue stops at the first of them, because it is no longer on the stage. Remove them first, or let them finish.` : '';
  if (!window.confirm(`Is ${holder.name} on the stage now? Finch records it as the bar or holder being measured. Nothing moves.${left}`)) return;
  await bookmarks.edit({ op: 'mount', holder_id: holder.id, previous: bookmarks.mounted });
  window.dispatchEvent(new Event('smi:ask-homed')); // loaded by hand: were the SmarActs homed?
}

export default function Bookmarks({ request, state, bookmarks, placing, manage, experiment, camera, notify }) {
  const { samples, holders = [], selected, select, marked, setMarked, mounted, active, proposal } = bookmarks;
  const [filter, setFilter] = useState(''), [action, setAction] = useState(''), [copyName, setCopyName] = useState('');
  const [busy, setBusy] = useState(false), [notice, setNotice] = useState('');
  const { list, target } = placing, holder = holders.find((h) => h.id === mounted);
  const words = filter.toLowerCase().split(/\s+/).filter(Boolean);
  const listed = list.filter((s) => {
    const text = [s.name, s.md.notes, s.md.project_name, ...Object.values(s.md.columns || {})].join(' ').toLowerCase();
    return words.every((w) => text.includes(w));
  });
  const enabled = state?.bookmarks_enabled && !busy;
  const why = selected ? recallBlocker(state, selected, mounted) : '';

  async function act(run, done = '') {
    setBusy(true);
    setNotice('');
    try {
      await run();
      setAction('');
      setNotice(done);
    } catch (err) {
      setNotice(err.message);
    } finally {
      setBusy(false);
    }
  }
  const submit = (op, extra, done) => act(() => bookmarks.edit({ op, ...version(selected), ...extra }), done);
  function choose(s) {
    select(s.id);
    setAction('');
    setNotice('');
    if (!hasPosition(s)) placing.choose(s.id);
  }
  async function goto() {
    const scope = await (await request('microscope-status')).json().catch(() => null);
    const both = state.capabilities?.plans.includes('move_stages'), poses = poseOf(selected) || {};
    const warning = both ? (Number.isFinite(poses.stage_x) ? '' : '\n\nThis sample was saved without the coarse stage (Huber), which stays where it is. Place it again if it is not in the beam.')
      : huberMoved(selected, scope?.pose)
      ? '\n\nThe coarse stage (Huber) moved since this was saved. Only the fine stage (piezo) moves, so the sample will not end up in the beam.' : '';
    const limit = state.bookmark_goto_max_um < 1e6 ? ` The fine stage moves at most ${state.bookmark_goto_max_um} µm per axis.` : '';
    const other = elsewhere(selected, proposal);
    const swap = other ? `\n\nThis sample belongs to ${other}. Finch first switches new data from ${proposal || 'no proposal'} to ${other}, for everyone.` : '';
    if (!window.confirm(`Move ${both ? 'both stages' : 'the fine stage (piezo)'} now to where ${selected.name} on ${selected.holder} was saved?${limit}${swap}${warning}`)) return;
    camera();
    const reply = await (await request('bookmark', undefined, 'POST',
      { op: 'goto', holder_id: selected.holder_id, ...version(selected) })).json();
    notify(`${selected.name}: ${reply.state} ${reply.message || ''}`);
  }
  return <section className="bookmark-layout">
    <label className="stage-holder"><b title="The bar or holder that carries the samples now in the beam">Bar or holder on the stage</b>
      <select aria-label="Bar or holder on the stage" value={mounted || ''} disabled={!enabled}
        onChange={(e) => act(() => putOnStage(bookmarks, holders.find((h) => h.id === e.target.value)))}>
        {!holder && <option value="">None recorded</option>}
        <HolderOptions holders={holders} proposal={proposal} />
      </select></label>
    <div className="actions">
      <button onClick={manage}>Samples and holders…</button>
      <button disabled={!marked.length} onClick={() => setMarked([])}>Clear {marked.length || ''} checked</button>
      {marked.length === 2 && <button disabled={!enabled} onClick={() => swapPositions(marked.map((m) => samples.find((s) => s.id === m.id)).filter(Boolean), act, bookmarks.edit)}>Swap positions…</button>}
    </div>
    {bookmarks.error && <small role="alert">{bookmarks.error}</small>}
    {!samples && !bookmarks.error && <small role="status">Loading samples…</small>}
    {samples && <small role="status">{list.length - placing.left} of {list.length} placed</small>}
    <FillBar fill={placing.fill} edit={bookmarks.edit} holder={holder?.name} />
    {holder && enabled && <ShiftBar list={list} holder={holder.name} edit={bookmarks.edit} />}
    {holder && enabled && <TurnBar bookmarks={bookmarks} request={request} short />}
    {holder && enabled && <Realign holder={holder} samples={list} edit={bookmarks.edit} act={act} />}
    {list.length > 12 && <input type="search" aria-label="Find a sample on this holder" placeholder="Find…" value={filter} onChange={(e) => setFilter(e.target.value)} />}
    {samples && holder && !list.length && <small>No samples on {holder.name} yet. Shift+click the camera image to add one, or put listed samples on it under Samples and holders.</small>}
    <ol className="bookmark-list" aria-label="Samples on the stage">{listed.map((s) => {
      const placed = hasPosition(s);
      return <li key={s.id} className={s.id === target?.id ? 'next' : ''}>
        <input type="checkbox" aria-label={`Mark ${s.name} for camera scans`} disabled={!placed} checked={marked.some((m) => m.id === s.id)}
          onChange={(e) => setMarked(e.target.checked ? [...marked, s] : marked.filter((m) => m.id !== s.id))} />
        <button className="scan" aria-pressed={s.id === selected?.id} onClick={() => choose(s)}
          title={s.md.to_confirm ? 'The position is worked out, not seen: check it on the camera, then confirm it' : placed ? 'Has a position' : 'Needs a position: choose it, then Shift+click it on the image'}>
          <span className={`placed ${placed ? (s.md.to_confirm ? 'maybe' : 'yes') : ''}`} aria-hidden="true">{placed ? (s.md.to_confirm ? '◐' : '●') : '○'}</span>
          <b>{s.name}</b>{s.id === active && ' · active'}
          {s.aligned && !s.aligned.ok && <small className="other-proposal">not aligned</small>}{s.aligned?.ok && <small title="Its surface was aligned to the beam">aligned</small>}
          {bookmarks.fates?.[s.id] && <small className={`fate ${bookmarks.fates[s.id].word.replace(' ', '-')}`}>{bookmarks.fates[s.id].word}</small>}
          {s.id === target?.id && <small>Shift+click it on the image</small>}
        </button>
      </li>;
    })}</ol>
    {selected && <section className="bookmark-detail" aria-label="Chosen sample">
      <h3>{selected.name}</h3>
      <small>{selected.holder || 'On no holder'}{selected.md.notes && ` · ${selected.md.notes}`}</small>
      {hasPosition(selected) && <small title="A saved position is both stages, X, Y and Z">Fine {['x', 'y', 'z'].map((a) => Number(poseOf(selected)[`piezo_${a}`]).toFixed(0)).join(', ')} µm · {Number.isFinite(poseOf(selected).stage_x)
        ? `coarse ${['x', 'y', 'z'].map((a) => Number(poseOf(selected)[`stage_${a}`]).toFixed(3)).join(', ')} mm` : 'coarse stage not saved: place it again'}</small>}
      {selected.aligned?.ok && <small title="Found by the alignment. Going to the sample and every measurement use it">Aligned {new Date(selected.aligned.at * 1000).toLocaleString([], { weekday: 'short', hour: '2-digit', minute: '2-digit' })}: angle {Number(selected.aligned.axes?.piezo_th ?? 0).toFixed(3)}°, height {Number(selected.aligned.axes?.piezo_y ?? 0).toFixed(0)} µm</small>}
      {selected.aligned && !selected.aligned.ok && <small className="other-proposal">The alignment failed ({selected.aligned.problem}). It was not measured. It is on the Samples page under “To look at again”.</small>}
      {selected.md.to_confirm && <small className="other-proposal">The position is worked out, not seen. Move there and look, then
        <button disabled={!enabled} onClick={() => act(() => bookmarks.edit({ op: 'confirm', samples: [version(selected)] }), 'Position seen and right.')}>I looked: it is right</button></small>}
      {elsewhere(selected, proposal) && <small className="other-proposal">Belongs to {selected.md.proposal}, not the active proposal</small>}
      <div className="actions">
        <button disabled={!!why || busy} title={why} onClick={() => act(goto)}>Move to now…</button>
        <button disabled={!enabled || selected.holder_id !== mounted} onClick={() => {
          camera();
          placing.choose(selected.id);
        }}>{hasPosition(selected) ? 'Place again' : 'Place on image'}</button>
        <button disabled={!enabled} aria-expanded={action === 'edit'} onClick={() => setAction(action === 'edit' ? '' : 'edit')}>Edit</button>
        <button onClick={() => experiment(selected)}>Queue in Experiment…</button>
      </div>
      {why && <small>{why}</small>}
      {action === 'edit' && <SampleEditor key={selected.id} sample={selected} edit={bookmarks.edit} close={() => setAction('')} />}
      <details>
        <summary>More</summary>
        <div className="actions">
          <button disabled={!enabled || selected.holder_id !== mounted} onClick={() => window.confirm(
            `Save where the stage is now as the position of ${selected.name}?`) && act(async () => {
            const pose = await (await request('click-position')).json();
            await bookmarks.edit({ op: 'place', ...version(selected), pose });
          }, 'Position saved.')}>Save the present position</button>
          <button disabled={!enabled} onClick={() => submit('active', {}, 'Marked as the active sample. Nothing moved.')}>Mark as active</button>
          <button disabled={!enabled || selected.scans > 0} title={selected.scans ? 'It has scans recorded' : undefined}
            onClick={() => window.confirm(`Delete ${selected.name}? It disappears for everyone.`)
              && act(() => bookmarks.edit({ op: 'remove', samples: [version(selected)] }))}>Delete</button>
        </div>
        <form className="actions" onSubmit={(e) => {
          e.preventDefault();
          submit('duplicate', { name: copyName }, 'Copied.');
        }}>
          <input aria-label="Name of the copy" placeholder="Name of a copy" value={copyName} maxLength={128} onChange={(e) => setCopyName(e.target.value)} />
          <button disabled={!enabled || !copyName.trim()}>Duplicate</button>
        </form>
      </details>
      <SampleRuns key={selected.id} sample={selected} />
    </section>}
    {state && !state.bookmarks_enabled && <small>Look only. Start Finch with --bookmarks to change samples.</small>}
    <output role="status">{notice}</output>
  </section>;
}
