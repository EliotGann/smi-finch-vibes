import React, { useEffect, useState } from 'react';
import { request } from '../ui';
import Measure from './Measure';
import ScanBuilder from './ScanBuilder';
import { elsewhere } from './sampleData';
import { usePersisted } from './usePersisted';

export function Experiment({ state, measuring, draftSample, openAddItem, bookmarks, acquire }) {
  const [custom, setCustom] = usePersisted('smi.custom.open', false);
  const [sample, setSample] = usePersisted('smi.custom.sample', ''), [project, setProject] = usePersisted('smi.custom.project', '');
  const [bookmark, setBookmark] = useState(null);
  const [busy, setBusy] = useState(false), [notice, setNotice] = useState('');
  const other = elsewhere(bookmark, bookmarks.proposal);
  const listed = (bookmarks.samples || []).filter(s => s.holder_id === bookmarks.mounted);
  const canQueue = !other && state?.connected && state.capabilities?.plans.includes('acquire_from_spec');

  useEffect(() => { if (measuring) setCustom(false); }, [measuring]);
  useEffect(() => {
    if (!draftSample) return;
    setSample(draftSample.name);
    setProject(draftSample.md?.project_name || '');
    setBookmark(draftSample);
    setNotice('');
    setCustom(true);
  }, [draftSample]);

  async function queue(item) {
    if (!item || busy || !canQueue) return;
    if (!window.confirm(`Add ${item.name} to the shared queue? Autostart may run it immediately.\n${JSON.stringify(item, null, 2)}`)) return;
    setBusy(true);
    setNotice('Submitting…');
    try {
      const reply = await request('qserver-addQueueItem', { item, pos: 'back' });
      setNotice(reply.success ? `Queued ${item.name} · ${reply.item?.item_uid || 'accepted'}`
        : reply.msg || 'QueueServer rejected the item.');
    } catch (err) {
      setNotice(`${err.message} Check the queue before submitting again.`);
    } finally {
      setBusy(false);
    }
  }
  return <section>
    <nav aria-label="Kinds of experiment">
      <button aria-current={custom ? undefined : 'page'} onClick={() => setCustom(false)}>Measure samples</button>
      <button aria-current={custom ? 'page' : undefined} onClick={() => setCustom(true)}>Custom scan</button>
    </nav>
    <div hidden={custom}><Measure state={state} bookmarks={bookmarks} request={acquire} /></div>
    <div hidden={!custom}>
    <p>Entering a single worker plan? <button onClick={openAddItem}>Open Queue → Add Item</button></p>
    <fieldset disabled={busy}>
      <legend>Compose acquisition</legend>
      <p className="custom-warning" role="note"><b>This measures where the stage is now.</b> The name below only labels the data; the stage does not go to the sample. To visit listed samples, use Measure samples.</p>
      {listed.length > 0 && <label>Label with a listed sample <select aria-label="Label with a listed sample" value={bookmark?.id || ''}
        onChange={e => { const found = listed.find(s => s.id === e.target.value); setBookmark(found || null); if (found) { setSample(found.name); setProject(found.md?.project_name || ''); } }}>
        <option value="">None: type a name</option>{listed.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>}
      <label>Sample name <input value={sample} onChange={e => { setSample(e.target.value); setBookmark(null); }} /></label>
      <label>Project <input value={project} onChange={e => setProject(e.target.value)} /></label>
      {bookmark && <small>Labelled as {bookmark.name} on {bookmark.holder}. Its position is not used.</small>}
    </fieldset>
    <ScanBuilder {...{ sample, project, bookmark, queue, busy, canQueue }} />
    <output role="status">{(other && `${bookmark.name} belongs to ${other}, but new data goes to ${bookmarks.proposal || 'an unknown proposal'}. Switch the proposal first.`) || notice || (!canQueue && 'Waiting for acquire_from_spec in the worker’s allowed list.')}</output>
    </div>
  </section>;
}
