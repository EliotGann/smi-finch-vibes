import React, { useEffect, useMemo, useRef, useState } from 'react';
import WorkspaceModes from '../WorkspaceModes';
import { createRoot } from 'react-dom/client';
import FinchHeader from 'finch-header';
import {
  ScanLine,
  FileText,
  ChartLine, ChartSpline,
  Settings2,
  ListVideo,
  BookOpen,
  Aperture,
  Camera,
  Crosshair,
  Target,
  ArrowRightLeft,
  Thermometer,
  FlaskConical,
  LayoutList,
  CircleHelp,
} from 'lucide-react';
import { DerivedLogbook } from './logbook';
import { findKey, onRequest, onUnlock, shareUnlock, openRun, openWindow, role, setShowing, showSample } from './windows';
import ReadingLogin from './ReadingLogin';
import Guard from './Guard';
import Help from './help/Help';
import { HelpLink } from './help/topic';
import ProposalPicker from './ProposalPicker';
import SelectionTools from './SelectionTools';
import Overview from './Overview';
import { learn } from './estimate';
import { kindOf } from './scanKinds';
import IqCompare from './IqCompare';
import { filterText, known, plainName, QuickFilters, scanLabel, ScanRow, SelectedScans, setLinks } from './scans';
import { useStaff } from './staff';
import { CatalogActivity, ErrorText, request, Select, Table, Tree, useData, useLive } from './ui';
import { Baselines, Collection, Explore, Export, TiledExport, Published, Primary, Process } from './analysis';

const Acquire = BEAMLINE_BUILD ? require('./acquire/app').default : null;
const controlRequest = BEAMLINE_BUILD ? require('./acquire/app').request : null;
const StatusBar = BEAMLINE_BUILD ? require('./StatusBar').default : null;

const pages = [
  ['Explore', ScanLine, ['Explore', 'Grid']],
  ['Overview', LayoutList],
  ['Derived logbook', BookOpen],
  ['Metadata', FileText, ['Run documents', 'Baseline / Config']],
  ['Primary', ChartLine],
  ['Compare I(q)', ChartSpline],
  ['Reduce', Settings2, ['Process', 'Collection', 'Export', 'Published reductions']],
  ['Help', CircleHelp],
];
const controls = BEAMLINE_BUILD ? [['Camera', Camera], ['Alignment', Crosshair], ['Beam setup', Target], ['Samples', FlaskConical], ['Sample exchanger', ArrowRightLeft], ['Environment', Thermometer], ['Experiment', Aperture], ['QueueServer', ListVideo], ['Control help', CircleHelp]] : [];

function Catalog({ known, search, setSearch, uids, select, locked, rev, session, only, setOnly }) {
  const user = session.result?.user;
  const cycles = useData('cycles', {});
  const [type, setType] = useState('anywhere'),
    [field, setField] = useState('sample_name'),
    [value, setValue] = useState('');
  const [asked, ask] = useState(0),
    [whole, setWhole] = useState(false),
    [limit, setLimit] = useState(25),
    [estimate, setEstimate] = useState(''),
    [suggestions, setSuggestions] = useState([]),
    [failure, setFailure] = useState('');
  const [counting, setCounting] = useState(false);
  const proposal = search.filters.find((f) => f[1] === 'data_session')?.[2];
  const cycle = search.filters.find((f) => f[1] === 'cycle')?.[2] || '';
  const project = search.filters.find((f) => f[1] === 'project_name')?.[2] || '';
  useEffect(() => setSuggestions([]), [field, type, search]);
  useEffect(() => setWhole(false), [search]);
  const props = useData(
    user && search.ready ? 'proposals' : null,
    { cycle },
    user,
  );
  const [counted, setCounted] = useState(false);
  const counts = useData(
    props.result && cycle ? 'proposal-counts' : null,
    { cycle },
    `${user} ${asked}`,
    counted ? 0 : 700,
  );
  useEffect(() => setCounted(Boolean(counts.result?.done)), [counts.result]);
  // Without a proposal only the newest scans of all come quickly, and those are of the current cycle.
  const slow = !proposal && cycle && cycle !== cycles.result?.current && search.filters.length === 1 && !whole;
  const projects = useData(proposal ? 'projects' : null, { session: proposal, cycle }, user);
  useEffect(() => {
    if (search.ready || session.loading || (!cycles.result && !cycles.error)) return;
    const saved = sessionStorage.getItem('smi.cycle');
    const initial =
      saved === '' || cycles.result?.options.includes(saved) ? saved : cycles.result?.current;
    const last = JSON.parse(localStorage.getItem('smi.proposal') || 'null');
    const again = user && last?.user === user && last.cycle === initial && last.session;
    filters([
      ...(initial ? [['exact', 'cycle', initial]] : []),
      ...(again ? [['exact', 'data_session', again]] : []),
    ]);
  }, [cycles.result, cycles.error, search.ready, session.loading]);
  useEffect(() => {
    setEstimate('');
    setCounting(false);
    if (!value.trim() || !search.ready || !proposal) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      setCounting(true);
      return request(
        'count',
        { filters: [...search.filters, [type, field, value.trim()]] },
        controller.signal,
      )
        .then((n) => {
          if (!controller.signal.aborted) setEstimate(`${n} matching runs`);
        })
        .catch(() => {})
        .finally(() => {
          if (!controller.signal.aborted) setCounting(false);
        });
    }, 650);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [value, field, type, search]);
  function filters(next) {
    setSearch({ ready: true, page: 0, filters: next });
  }
  // Opened again on this computer, the window goes straight back to this proposal.
  function remember(cycle, session) {
    localStorage.setItem('smi.proposal', JSON.stringify({ user, cycle, session }));
  }
  function widen() {
    sessionStorage.setItem('smi.cycle', '');
    remember('', proposal);
    filters(search.filters.filter((f) => f[1] !== 'cycle' && !(f[1] === 'data_session' && search.filters.some((g) => g[0] === 'scan'))));
  }
  function scope(key, value) {
    const levels = ['cycle', 'data_session', 'project_name'];
    const replaced = levels.slice(levels.indexOf(key));
    // Another cycle keeps the proposal: comparing with last time is what people change it for.
    const next = search.filters.filter((f) => !replaced.includes(f[1]) || (key === 'cycle' && f[1] === 'data_session'));
    if (key === 'cycle') sessionStorage.setItem('smi.cycle', value);
    if (key === 'data_session') remember(cycle, value);
    if (key === 'cycle' && proposal) remember(value, proposal);
    filters(value ? [...next, ['exact', key, value]] : next);
  }
  function append(t, k, v) {
    const number = t === 'anywhere' && v.trim().match(/^#?(\d{4,8})$/)?.[1];
    // A number means one scan, so what was filtered before must not hide it.
    if (number) filters([...search.filters.filter((f) => ['cycle', 'data_session'].includes(f[1])), ['scan', 'scan_id', number]]);
    // Within a proposal any part of a sample name is found quickly; the search of all fields knows whole words only.
    else if (t === 'anywhere' && proposal && v.trim()) filters([...search.filters, ['like', 'sample_name', `%${v.trim()}%`]]);
    else if (v.trim()) filters([...search.filters, [t, k, v.trim()]]);
  }
  const controls = (
    <fieldset disabled={locked}>
      <legend>Search catalog</legend>
      <div className="primary-filters">
        <label>
          Cycle
          <select value={cycle} onChange={(e) => scope('cycle', e.target.value)}>
            <option value="">All cycles</option>
            {cycles.result?.options.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
        </label>
        <div className="proposal-filter">
          <span>Proposal</span>
          <ProposalPicker
            listed={props.result}
            loading={props.loading}
            away={Boolean(props.result ? props.result.tiled : cycles.result?.facility === false)}
            counts={counts.result?.counts || {}}
            done={counted || Boolean(counts.error)}
            cycle={cycle}
            value={proposal || ''}
            choose={(session) => scope('data_session', session)}
            refresh={() => ask((n) => n + 1)}
          />
        </div>
        <label>
          Project
          <select
            aria-label="Filter project"
            disabled={!proposal}
            value={project}
            onChange={(e) => scope('project_name', e.target.value)}
          >
            <option value="">{proposal ? 'All projects' : 'Select a proposal first'}</option>
            {projects.result?.map((p) => (
              <option key={p.value} value={p.value}>
                {p.value} ({p.count})
              </option>
            ))}
          </select>
        </label>
      </div>
      <QuickFilters filters={search.filters} change={filters} />
      <label title="Hides scans without a sample name, scans of motors only used to find a position, and calibrations. It goes by the plan, the motors and the name, so it is a good guess, not a certainty.">
        <input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} /> Only measurements
      </label>
      <ErrorText value={failure || cycles.error || props.error || projects.error} />
      <form
        onSubmit={(e) => {
          e.preventDefault();
          append(type, field, value);
          setValue('');
        }}
      >
        <details className="match-options">
          <summary>Match options · {type === 'anywhere' ? (proposal ? 'part of the sample name' : 'whole words, all fields') : type}</summary>
          <Select
            label="Match"
            value={type}
            set={setType}
            options={['anywhere', 'like', 'contains', 'exact']}
          />
          {type !== 'anywhere' && (
            <label>
              Metadata field{' '}
              <input required value={field} onChange={(e) => setField(e.target.value)} />
            </label>
          )}
        </details>
        <input
          required
          aria-label="Search value"
          placeholder={proposal ? 'Part of a sample name, scan number…' : 'Sample name, scan number…'}
          list="smi-values"
          value={value}
          onChange={(e) => setValue(e.target.value)}
        />
        <button>Search</button>
        {type !== 'anywhere' && (
          <button
            type="button"
            onClick={async () => {
              try {
                setSuggestions(await request('suggest', { field, filters: search.filters }));
              } catch (e) {
                setFailure(e.message);
              }
            }}
          >
            Suggest values
          </button>
        )}
        <datalist id="smi-values">
          {suggestions.map((v) => (
            <option key={v.value} value={v.value} />
          ))}
        </datalist>
      </form>
      {counting ? (
        <small role="status" className="working">
          Counting matching scans…
        </small>
      ) : (
        estimate && <small>{estimate}</small>
      )}
      {search.filters.length > 0 && (
        <details>
          <summary>Active filters ({search.filters.length})</summary>
          {search.filters.map(([t, k, v], i) => (
            <button
              key={i}
              onClick={() =>
                ['cycle', 'project_name', 'data_session'].includes(k)
                  ? scope(k, '')
                  : filters(search.filters.filter((_, j) => i !== j))
              }
            >
              Remove {filterText([t, k, v])} ×
            </button>
          ))}
          <button onClick={() => filters(search.filters.filter((f) => ['cycle', 'data_session'].includes(f[1])))}>
            Clear the search, keep the proposal
          </button>
        </details>
      )}
      <details>
        <summary>Batch selection</summary>
        <label>
          Batch limit{' '}
          <input
            type="number"
            min="1"
            max="32"
            value={limit}
            onChange={(e) => setLimit(+e.target.value)}
          />
        </label>
        <button
          disabled={!search.ready || limit < 1 || limit > 32}
          onClick={async () => {
            try {
              select(await request('matches', { filters: search.filters, limit }));
              setFailure('');
            } catch (e) {
              setFailure(e.message);
            }
          }}
        >
          Select newest matching scans
        </button>
      </details>
      <SelectionTools uids={uids} select={select} locked={locked} />
    </fieldset>
  );
  return (
    <div className="catalog">
      {controls}
      {search.ready && !session.loading && slow && (
        <p className="choose-first">
          Choose a proposal to see its scans from {cycle}.{' '}
          <button type="button" onClick={() => setWhole(true)}>
            List the whole cycle (slow)
          </button>
        </p>
      )}
      {search.ready && !session.loading && !slow && (
        <ScanResults
          key={JSON.stringify([search, user, rev])}
          known={known}
          filters={search.filters}
          counted={Boolean(proposal)}
          widen={cycle && (proposal || search.filters.some((f) => f[0] === 'scan')) ? widen : null}
          uids={uids}
          select={select}
          locked={locked}
          only={only}
        />
      )}
    </div>
  );
}

const rowHeight = 52;
function ScanResults({ known, filters, counted, widen, uids, select, locked, only }) {
  const [rows, setRows] = useState([]),
    [total, setTotal] = useState(null);
  const [loading, setLoading] = useState(true),
    [slow, setSlow] = useState(false),
    [error, setError] = useState('');
  const [find, setFind] = useState(''),
    [top, setTop] = useState(0);
  const cursor = useRef(0),
    pending = useRef(null),
    counting = useRef(null),
    list = useRef(null);
  const seen = useRef(new Set());
  async function load() {
    if (pending.current || cursor.current === null) return;
    const controller = new AbortController();
    pending.current = controller;
    setLoading(true);
    setError('');
    try {
      const page = cursor.current;
      const result = await request('search', { filters, page }, controller.signal);
      if (controller.signal.aborted) return;
      const added = result.rows.filter((row) => {
        if (seen.current.has(row.uid)) return false;
        seen.current.add(row.uid);
        known.set(row.uid, row);
        return true;
      });
      setRows((previous) => [...previous, ...added]);
      cursor.current = result.more ? page + 1 : null;
      if (!result.more) setTotal(seen.current.size);
      else if (!page && counted)
        request('count', { filters }, counting.current.signal).then(setTotal, () => {});
    } catch (e) {
      if (!controller.signal.aborted) setError(e.message);
    } finally {
      if (!controller.signal.aborted) {
        pending.current = null;
        setLoading(false);
      }
    }
  }
  useEffect(() => {
    if (!loading) return;
    const timer = setTimeout(() => setSlow(true), 3000);
    return () => {
      clearTimeout(timer);
      setSlow(false);
    };
  }, [loading]);
  useEffect(() => {
    counting.current = new AbortController();
    load();
    return () => {
      counting.current.abort();
      pending.current?.abort();
      pending.current = null;
    };
  }, []); // The parent keys this list by query, identity and refresh revision.
  const shown = useMemo(() => (only ? rows.filter((row) => kindOf(row) === 'measurement') : rows), [only, rows]);
  const visibleRows = useMemo(
    () =>
      find
        ? shown.filter((row) =>
            Object.values(row).some((value) =>
              String(value).toLowerCase().includes(find.toLowerCase()),
            ),
          )
        : shown,
    [find, shown],
  );
  const start = Math.max(0, Math.floor(top / rowHeight) - 4);
  // CSS caps the list at 480px (12 rows); overscan four rows on either side.
  const windowRows = visibleRows.slice(start, start + 20);
  const additional =
    visibleRows.length > 32
      ? []
      : visibleRows.map((row) => row.uid).filter((uid) => !uids.includes(uid));
  return (
    <section className="scan-results" aria-label="Scan results" id="scan-results">
      <h3>Scan results</h3>
      <ErrorText value={error} />
      <p role="status" className={loading ? 'working' : ''}>
        {total !== null
          ? `${rows.length} of ${total} runs loaded`
          : rows.length > 0 && `Newest ${rows.length} runs loaded`}
        {only && rows.length > shown.length && `, ${rows.length - shown.length} alignment and test scans hidden`}
        {loading && ' Searching catalog…'}
        {slow && ' The first look at older or large proposals can take up to a minute.'}
      </p>
      {widen && total === 0 && !loading && (
        <p className="choose-first">
          Nothing found in this cycle{filters.length > 2 && ' with these filters'}.{' '}
          <button type="button" onClick={widen}>
            Look in all cycles
          </button>
        </p>
      )}
      <label>
        Find in loaded scans{' '}
        <input
          type="search"
          value={find}
          onChange={(e) => {
            list.current.scrollTop = 0;
            setTop(0);
            setFind(e.target.value);
          }}
        />
      </label>
      <div className="list-selection" aria-label="Scan selection">
        <button
          disabled={locked || !additional.length || additional.length + uids.length > 32}
          title="Add all matching loaded scans (32 selections maximum)"
          onClick={() => select([...uids, ...additional])}
        >
          Select all shown
        </button>
        <button disabled={locked || !uids.length} onClick={() => select([])}>
          Unselect all
        </button>
        <small aria-live="polite">{uids.length} selected{(() => {
          const hidden = uids.filter((u) => !seen.current.has(u)).length;
          return hidden ? `, ${hidden} not in this list` : '';
        })()}</small>
      </div>
      <ul
        className="scan-window"
        ref={list}
        tabIndex={0}
        aria-label="Scrollable scans"
        onScroll={(e) => {
          const el = e.currentTarget;
          setTop(el.scrollTop);
          if (
            !locked &&
            !error &&
            !find &&
            el.scrollTop + el.clientHeight >= el.scrollHeight - rowHeight * 3
          )
            load();
        }}
      >
        <li aria-hidden="true" style={{ height: start * rowHeight }} />
        {windowRows.map((r, i) => (
          <li
            key={r.uid}
            aria-posinset={start + i + 1}
            aria-setsize={visibleRows.length}
            style={{ height: rowHeight }}
          >
            <input
              type="checkbox"
              aria-label={'Compare ' + r.scan_id}
              disabled={locked}
              checked={uids.includes(r.uid)}
              onChange={() =>
                select(uids.includes(r.uid) ? uids.filter((k) => k !== r.uid) : [...uids, r.uid])
              }
            />
            <ScanRow row={r} disabled={locked} aria-pressed={uids.includes(r.uid)} onClick={() => select([r.uid])} />
          </li>
        ))}
        <li
          aria-hidden="true"
          style={{
            height: Math.max(0, visibleRows.length - start - windowRows.length) * rowHeight,
          }}
        />
      </ul>
      {cursor.current !== null && (
        <button disabled={locked || loading} onClick={load}>
          {error ? 'Retry' : 'Load more scans'}
        </button>
      )}
    </section>
  );
}

function Metadata({ uids, metadata, rev }) {
  const { result, error } = useData(uids.length > 1 ? 'metadata-list' : null, { uids }, rev);
  const [diff, setDiff] = useState(false);
  const [search, setSearch] = useState('');
  const term = search.trim().toLowerCase();
  const compare = uids.length > 1;
  function flatten(obj, prefix = '', out = Object.create(null)) {
    for (const [k, v] of Object.entries(obj || {})) {
      const path = prefix ? `${prefix}.${k}` : k;
      if (v && typeof v === 'object' && !Array.isArray(v) && Object.keys(v).length) flatten(v, path, out);
      else out[path] = v;
    }
    return out;
  }
  const showTable = compare || term !== '';
  const records = showTable ? uids.map(u => flatten(compare ? result?.[u] : metadata)) : [];
  const keys = [...new Set(records.flatMap(Object.keys))].filter(k => {
    const values = records.map(r => JSON.stringify(r[k]));
    return (!compare || !diff || new Set(values).size > 1) &&
      (k.toLowerCase().includes(term) || values.some(v => v?.toLowerCase().includes(term)));
  });
  return <>
      <label>Search run documents <input type="search" value={search} placeholder="Key or value…"
        onChange={e => setSearch(e.target.value)} /></label>
      {compare && <label>
        <input type="checkbox" checked={diff} onChange={(e) => setDiff(e.target.checked)} />
        Differing metadata only
      </label>}
      {compare && !result ? <p>{error || 'Loading comparison…'}</p> : !showTable ?
        <Tree name="Run documents" value={metadata} expandedDepth={2} /> :
        keys.length ? <Table key={`${term}/${diff}`} rows={keys.map(k => Object.fromEntries([
          ['field', k], ...uids.map((u,i) => [compare ? scanLabel(u) : 'value', records[i][k]])
        ]))} /> : <p>No matching fields.</p>}
  </>;
}

const TITLES = { QueueServer: 'Queue', Reduce: 'Process data', 'Control help': 'Help' };

function SidePanel({ id, title, label, defaultPinned = false, hidden, summary, children }) {
  const preference = `smi.${label}.pinned`;
  const [drawer, setDrawer] = useState(() =>
    (sessionStorage.getItem(preference) ?? (defaultPinned ? 'yes' : 'no')) === 'yes' ? 'pinned' : null,
  );
  const dock = useRef(null),
    trigger = useRef(null),
    leave = useRef(null);
  function cancelLeave() {
    clearTimeout(leave.current);
  }
  function dismiss(restore = false) {
    cancelLeave();
    setDrawer(null);
    if (restore) trigger.current?.focus();
  }
  useEffect(() => {
    const region = dock.current;
    const enter = (event) => {
      if (event.pointerType !== 'mouse') return;
      cancelLeave();
      leave.current = setTimeout(() => setDrawer((prev) => prev || 'preview'), 350); // not when the pointer only passes
    };
    const exit = (event) => {
      if (event.pointerType !== 'mouse') return;
      cancelLeave();
      leave.current = setTimeout(
        () => setDrawer((prev) => (prev === 'preview' ? null : prev)),
        220,
      );
    };
    region.addEventListener('pointerenter', enter);
    region.addEventListener('pointerleave', exit);
    return () => {
      cancelLeave();
      region.removeEventListener('pointerenter', enter);
      region.removeEventListener('pointerleave', exit);
    };
  }, []);
  useEffect(() => {
    if (drawer !== 'preview') return;
    const outside = (e) => {
      if (!dock.current?.contains(e.target)) dismiss();
    };
    const escape = (e) => {
      if (e.key === 'Escape') dismiss(dock.current?.contains(document.activeElement));
    };
    document.addEventListener('pointerdown', outside);
    document.addEventListener('keydown', escape);
    return () => {
      document.removeEventListener('pointerdown', outside);
      document.removeEventListener('keydown', escape);
    };
  }, [drawer]);
  return (
    <div hidden={hidden} ref={dock} className={'scan-sidebar ' + (drawer || 'collapsed')}>
      <button className="scans-tile" ref={trigger} aria-controls={id} aria-expanded={Boolean(drawer)}
        onClick={() => {
          cancelLeave();
          sessionStorage.setItem(preference, drawer === 'pinned' ? 'no' : 'yes');
          setDrawer(drawer === 'pinned' ? null : 'pinned');
        }}>
        <b>{drawer === 'pinned' ? 'Hide' : 'Show'} {title || label}</b>
        {summary}
      </button>
      <div id={id} className="side-panel" hidden={!drawer}>{children}</div>
    </div>
  );
}

// A reload must not lose what someone was looking at.
function restoreSelection() {
  try {
    const rows = JSON.parse(sessionStorage.getItem('smi.selected') || '[]');
    rows.forEach((row) => known.set(row.uid, row));
    return rows.map((row) => row.uid);
  } catch {
    return [];
  }
}

function Workspace({ lock }) {
  const [bookmarkSlot, setBookmarkSlot] = useState(null), [exchanger, setExchanger] = useState(false);
  const [staff, toggleStaff] = useStaff(BEAMLINE_BUILD && role !== 'analysis' ? () => controlRequest('direct-beam', undefined, 'POST', { action: 'leave' }) : undefined);
  const [page, setPage] = useState(() => !BEAMLINE_BUILD || role === 'analysis' ? (pages.some(([name, , views]) => (views || [name]).includes(sessionStorage.getItem('smi.page'))) ? sessionStorage.getItem('smi.page') : 'Explore')
    : window.location.hash === '#experiment' ? 'Experiment' : role === 'control' ? (controls.some(([name]) => name === sessionStorage.getItem('smi.control') && (name !== 'Beam setup' || Number(sessionStorage.getItem('smi.staffUntil')) > Date.now())) ? sessionStorage.getItem('smi.control') : 'Camera') : 'Explore'),
    [inspect, showInspector] = useState(false);
  const [search, setSearch] = useState({ filters: [], page: 0 }),
    [uids, setUids] = useState(() => (role === 'control' ? [] : restoreSelection())),
    [choice, setStream] = useState('primary');
  const [frame, setFrame] = useState(0),
    [live, setLive] = useState(false),
    [revision, refresh] = useState(0),
    [sessionRev, setSessionRev] = useState(0);
  const [items, setItems] = useState([]),
    [failure, notify] = useState(''),
    [challenge, setChallenge] = useState(null),
    [job, setJob] = useState(null);
  const [masks, setMasks] = useState({});
  const [only, setOnlyNow] = useState(() => localStorage.getItem('smi.only') === 'yes');
  const setOnly = (on) => { localStorage.setItem('smi.only', on ? 'yes' : 'no'); setOnlyNow(on); };
  const [recipe, setRecipe] = useState({
    geometry: 'transmission',
    transmission: '{}',
    grazing: '{}',
  });
  const uid = uids[0];
  const session = useData('session', {}, sessionRev),
    meta = useData(uid ? 'metadata' : null, { uid }, revision),
    [linkRev, setLinkRev] = useState(0),
    connections = useData(role === 'control' ? null : 'references', {}, `${revision}:${linkRev}`);
  setLinks(connections.result);
  if (meta.result && known.get(uid)?.scan_id == null) // opened from elsewhere, so no list has shown it
    known.set(uid, { uid, ...['scan_id', 'sample_name'].reduce((row, key) => ({ ...row, [key]: meta.result.metadata?.start?.[key] }), {}) });
  const streams = (meta.result?.streams || []).filter((s) => s !== 'baseline');
  const publications = useData(uid && session.result?.user ? 'published-revisions' : null, { uid }, revision);
  const stream = streams.includes(choice)
    ? choice
    : streams.includes('primary')
      ? 'primary'
      : streams[0];
  const needs = ['Primary', 'Explore', 'Grid'].includes(page);
  const sub = useLive(uid, live),
    fallback = live && (sub.fallback || stream !== 'primary');
  const liveRev = live ? `${revision}:${sub.tick}` : revision;
  const data = useData(
    needs && uid && stream ? 'scalars' : null,
    { uid, stream },
    liveRev,
    fallback ? 5000 : 0,
  );
  const latest = useData(
    live ? 'search' : null,
    { filters: search.filters, page: 0 },
    sub.newRuns,
    live && (sub.fallback || !uid) ? 10000 : 0,
  );
  useEffect(() => {
    let mounted = true;
    request('job')
      .then((j) => {
        if (mounted && j.state === 'running') setJob(j);
      })
      .catch((e) => {
        if (mounted) notify(e.message);
      });
    return () => {
      mounted = false;
    };
  }, []);
  useEffect(() => {
    const newest = latest.result?.rows[0]?.uid;
    if (live && newest && newest !== uid) {
      setUids([newest]);
      setFrame(0);
    }
  }, [latest.result, live]);
  function select(next) {
    if (next.length > 32) {
      notify('Select at most 32 scans');
      return;
    }
    setUids(next);
    setFrame(0);
  }
  function reset() {
    setUids([]);
    setItems([]);
    setMasks({});
    setRecipe({ geometry: 'transmission', transmission: '{}', grazing: '{}' });
    setSearch({ filters: [], page: 0 });
    setLive(false);
    setSessionRev((n) => n + 1);
    refresh((n) => n + 1);
  }
  useEffect(() => {
    if (job?.state !== 'running') return;
    let stopped = false,
      timer;
    async function poll() {
      try {
        const next = await request('job');
        if (stopped) return;
        setJob(next);
        if (next.state === 'running') timer = setTimeout(poll, 750);
        else {
          if (next.label === 'Sign in') {
            setChallenge(null);
            if (next.state === 'complete') reset();
          }
          if (next.label === 'Reduction' && next.state === 'complete') {
            const done = Array.isArray(next.result) ? next.result : next.result.done || [];
            if (done.length && next.elapsed && !next.result.directory && !next.result.skipped?.length && done.every((u) => known.get(u)?.n_steps != null))
              learn(next.elapsed, done.map((u) => known.get(u)));
            if (next.result.stage && done.length)
              setItems((current) =>
                [
                  ...current,
                  ...done
                    .filter((u) => !current.some((i) => i.uid === u))
                    .map((uid) => ({ uid, label: uid, pin: false })),
                ].slice(0, 32),
              );
          }
          refresh((n) => n + 1);
        }
      } catch (e) {
        if (!stopped) {
          notify(e.message);
          timer = setTimeout(poll, 3000);
        }
      }
    }
    poll();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [job?.state]);
  useEffect(() => {
    // Good news need no click to go away. Failures and written folders stay.
    if (job?.state !== 'complete' || job.result?.directory || job.result?.export_error || Object.keys(job.result?.failures || {}).length) return;
    const timer = setTimeout(() => setJob((now) => (now?.state === 'running' ? now : null)), 8000);
    return () => clearTimeout(timer);
  }, [job]);
  async function start(action, args) {
    notify('');
    try {
      const value = await request(action, args);
      if (action === 'login') setChallenge(value);
      setJob({ state: 'running', label: action === 'login' ? 'Sign in' : action });
      return true;
    } catch (e) {
      notify(e.message);
    }
  }
  const control = controls.some(([name]) => name === page);
  useEffect(() => {
    if (role !== 'control') sessionStorage.setItem('smi.selected', JSON.stringify(uids.map((u) => known.get(u) || { uid: u })));
  }, [uids, meta.result]);
  useEffect(() => {
    if (role === 'analysis') sessionStorage.setItem('smi.page', page);
    if (role === 'control') sessionStorage.setItem('smi.control', page); // a reload comes back here
  }, [page]);
  useEffect(() => {
    if (!staff && page === 'Beam setup') setPage('Camera');
  }, [staff, page]);
  const section = pages.find(([name, , views]) => (views || [name]).includes(page));
  const sectionName = section?.[0];
  const lastAnalysis = useRef('Explore');
  const lastView = useRef({});
  function changePage(p) {
    const destination = pages.find(([name, , views]) => (views || [name]).includes(p));
    if (destination) {
      lastAnalysis.current = p;
      lastView.current[destination[0]] = p;
    }
    setPage(p);
    if (p !== 'Explore') setLive(false);
  }
  useEffect(() => {
    if (role === 'control') return;
    const show = (run) => {
      const [id, page = 'Explore'] = run.split('@');
      select([id]);
      changePage(page);
      setLive(false);
    };
    const follow = () => {
      changePage('Explore');
      setLive(true);
    };
    const stops = [onRequest('analysis', 'open-run', show), onRequest('analysis', 'follow', follow)];
    const run = window.location.hash.match(/^#run=(.+)$/)?.[1];
    if (run) show(decodeURIComponent(run));
    if (window.location.hash === '#follow') follow();
    if (run || window.location.hash === '#follow')
      window.history.replaceState(null, '', window.location.pathname + window.location.search);
    return () => stops.forEach((stop) => stop());
  }, []);
  useEffect(() => setShowing(control ? 'control' : 'analysis'), [control]);
  useEffect(() => {
    const show = () => changePage(control ? 'Control help' : 'Help');
    window.addEventListener('finch-help', show);
    return () => window.removeEventListener('finch-help', show);
  }, [control]);
  const sampleId = meta.result?.metadata?.start?.sample_id;
  useEffect(() => {
    const close = (e) => {
      const menu = document.querySelector('.account[open]');
      if (menu && (e.key === 'Escape' || (e.type === 'pointerdown' && !e.composedPath().includes(menu)))) menu.open = false;
    };
    document.addEventListener('pointerdown', close);
    document.addEventListener('keydown', close);
    return () => {
      document.removeEventListener('pointerdown', close);
      document.removeEventListener('keydown', close);
    };
  }, []);
  return (
    <>
      <a className="skip-link" href="#content" onClick={(e) => { e.preventDefault(); (document.querySelector('.page-rail [aria-current]') || document.querySelector('main'))?.focus(); }}>Skip to the pages</a>
      <FinchHeader
        title={{ control: 'SMI Control', analysis: 'SMI Analysis', both: 'SMI Finch' }[role]}
        logoUrl=""
        rightSlot={
          <>
            {role === 'both' ? <WorkspaceModes current={control ? 'Control' : 'Analysis'}
              change={mode => changePage(mode === 'Control' ? 'Camera' : lastAnalysis.current)} /> : null}
            {!BEAMLINE_BUILD ? null : role === 'both' ? <button className="other-window"
                title="Analysis opens in a new window and this one becomes Control"
                onClick={() => {
                  openWindow('analysis');
                  window.location.search = '?window=control';
                }}>Use two windows</button> :
              <button className="other-window" onClick={() => openWindow(role === 'control' ? 'analysis' : 'control')}>
                Open {role === 'control' ? 'Analysis' : 'Control'} window
              </button>}
            <div className="header-actions">
              {BEAMLINE_BUILD && role !== 'analysis' && <button className="staff-switch" aria-pressed={staff} onClick={toggleStaff}>
                {staff ? 'Hide staff tools' : 'Staff tools'}
              </button>}
              {role !== 'control' && <>
              <button className="refresh-data" onClick={() => refresh((n) => n + 1)}>
                Refresh data
              </button>
              <button aria-expanded={inspect} onClick={() => showInspector(!inspect)}>
                {inspect ? 'Hide' : 'Show'} inspector
              </button>
              </>}
              {!control && <ReadingLogin user={session.result?.user} loading={session.loading} challenge={challenge} job={job}
                start={() => start('login', {})} cancel={() => request('cancel').catch((e) => notify(e.message))}
                logout={async () => {
                  try {
                    await request('logout');
                    reset();
                  } catch (e) {
                    notify(e.message);
                  }
                }} />}
              <details className="account">
                <summary>Session</summary>
                <div>
                  <button onClick={lock}>Lock workstation</button>
                </div>
              </details>
              {role !== 'control' && <button
                disabled={!search.ready}
                onClick={() => {
                  changePage('Explore');
                  setLive(!live);
                }}
              >
                {live ? 'Stop following' : 'Follow newest scan'}
              </button>}
            </div>
          </>
        }
      />
      {BEAMLINE_BUILD && control && <StatusBar navigate={changePage} staff={staff} onExchanger={setExchanger} />}
      <CatalogActivity />
      {job && job.label !== 'Sign in' && (
        <div className="job-status" role="status">
          <strong>
            {job.label === 'Reduction' ? 'Processing' : job.label}: {{ complete: 'done', running: 'working' }[job.state] || job.state}
          </strong>{' '}
          {job.elapsed != null && <span>· {job.elapsed} s </span>}
          {job.state === 'running' && (
            <>
              <progress
                aria-label="Processing progress"
                max={job.total || 1}
                value={job.total ? job.current : undefined}
              />{' '}
              {job.cancelling ? 'Cancelling: this takes a few seconds, the present step is finished first…' : job.stage?.replaceAll('_', ' ').replace('/', ' of ')}{' '}
              {job.total > 1 &&
                `${job.current}/${job.total} (${Math.round((100 * job.current) / job.total)}%)`}
            </>
          )}
          {job.stages?.length > 0 && (
            <details>
              <summary>Processing stages</summary>
              {job.stages.map(({ stage, seconds }, i) => (
                <div key={i}>
                  {seconds} s · {stage.replaceAll('_', ' ')}
                </div>
              ))}
            </details>
          )}
          {job.error}
          {job.result?.export_error && (
            <ErrorText
              value={`Reduction finished; proposal export failed: ${job.result.export_error}`}
            />
          )}
          {job.result?.directory && <span> Wrote {job.result.directory}</span>}
          {job.result && typeof job.result === 'object' && !Array.isArray(job.result) && (
            <Tree name="Job outcomes" value={job.result} />
          )}
          {job.state === 'running' && (
            <button title="Cancelling takes a few seconds: the present step is finished first" onClick={() => request('cancel').catch((e) => notify(e.message))}>
              Cancel job
            </button>
          )}
          {job.state !== 'running' && <button aria-label="Close this message" onClick={() => setJob(null)}>×</button>}
        </div>
      )}
      <ErrorText value={failure || session.error || meta.error || data.error} />
      <div className="workspace">
        <div className="workspace-rail">
        {BEAMLINE_BUILD && role !== 'analysis' && <div ref={setBookmarkSlot} />}
        {role !== 'control' && <SidePanel id="scan-panel" label="scans" defaultPinned hidden={control || page === 'Derived logbook' || page === 'Help'} summary={<>
            <span>{uids.length} selected</span>
            {uid && (
              <small title={uid}>
                {meta.result?.metadata?.start?.scan_id != null
                  ? `#${meta.result.metadata.start.scan_id}`
                  : uid.slice(0, 8)}{' '}
                {meta.result?.metadata?.start?.sample_name}
              </small>
            )}
          </>}>
            <Catalog
              session={session}
              search={search}
              known={known}
              setSearch={setSearch}
              uids={uids}
              select={select}
              locked={live}
              rev={revision}
              only={only}
              setOnly={setOnly}
            />
        </SidePanel>}
        <nav className="page-rail" aria-label={control ? 'Control tools' : 'Analysis tools'}>
          {(control ? controls.filter(([name]) => (staff || name !== 'Beam setup') && (name !== 'Sample exchanger' || staff || exchanger)) : pages).map(([name, Icon, views]) => (
            <button
              key={name}
              aria-current={(control ? page : sectionName) === name ? 'page' : undefined}
              onClick={() => changePage(lastView.current[name] || views?.[0] || name)}
            >
              <Icon size={18} aria-hidden="true" />
              {TITLES[name] || name}
            </button>
          ))}
        </nav>
        </div>
        {BEAMLINE_BUILD && control ? <Acquire page={page} navigate={changePage} SidePanel={SidePanel} bookmarkSlot={bookmarkSlot} staff={staff} openRun={openRun} /> : <main>
          <h2>{TITLES[sectionName] || sectionName}{sectionName === 'Compare I(q)' && <HelpLink id="see-results" title="How to see and compare the results" />}</h2>
          <Guard name={page}>
          {sectionName !== 'Explore' &&
            section?.[2] && <nav aria-label={`${sectionName} views`}>
              {section[2].map(view => <button key={view} aria-current={page === view ? 'page' : undefined}
                onClick={() => changePage(view)}>{view}{view === 'Published reductions' && publications.result?.length > 0 && ` (${publications.result.length})`}</button>)}
            </nav>}
          {!control && page !== 'Derived logbook' && page !== 'Help' && uid && (
            <div className="scan-heading">
              <SelectedScans uids={uids} known={known} select={select} />
              {BEAMLINE_BUILD && sampleId && <button onClick={() => showSample(sampleId)}>Show sample in Control</button>}
              {sectionName === 'Explore' && <Select label="Image view" options={['One image per scan', 'Grid']}
            value={page === 'Grid' ? 'Grid' : 'One image per scan'} set={value => changePage(value === 'Grid' ? 'Grid' : 'Explore')} />}
              {(needs || page === 'Export') && streams.length > 1 && (
                <Select
                  label="Stream"
                  options={streams}
                  value={stream}
                  set={(s) => {
                    setStream(s);
                    setFrame(0);
                  }}
                />
              )}
            </div>
          )}
          {page === 'Help' ? <Help /> : page === 'Derived logbook' ? (
            <DerivedLogbook key={sessionRev} revision={revision} />
          ) : page === 'Collection' ? (
            <Collection items={items} setItems={setItems} rev={revision} notify={notify} />
          ) : page === 'Overview' ? (
            <Overview filters={search.filters} only={only} setOnly={setOnly} rev={revision}
              open={(list) => { select(list); changePage('Explore'); }} />
          ) : !uid ? (
            <p>Select a scan in the Scans panel.</p>
          ) : (
            <>
              {page === 'Run documents' && (
                <Metadata uids={uids} metadata={meta.result?.metadata || {}} rev={revision} />
              )}
              {page === 'Primary' && (
                <Primary
                  key={`${uid}/${stream}`}
                  columns={data.result?.columns || {}}
                  frame={frame}
                  setFrame={(index) => {
                    setFrame(index);
                    changePage('Explore');
                  }}
                  compare={uids.slice(1)}
                  stream={stream}
                  rev={revision}
                  startDoc={meta.result?.metadata?.start}
                />
              )}
              {page === 'Baseline / Config' && <Baselines uids={uids} rev={revision} />}
              {['Explore', 'Grid'].includes(page) && (
                <Explore
                  key={`${uid}/${stream}`}
                  uids={uids}
                  columns={data.result?.columns || {}}
                  stream={stream}
                  images={data.result?.images || {}}
                  frame={frame}
                  setFrame={setFrame}
                  grid={page === 'Grid'}
                  live={live}
                  fallback={fallback}
                  setLive={setLive}
                  rev={liveRev}
                  start={start}
                  savedRois={data.result?.rois}
                  job={job}
                  masks={masks}
                  setMasks={setMasks}
                  notify={notify}
                  updated={() => refresh((n) => n + 1)}
                  startDoc={meta.result?.metadata?.start}
                />
              )}
              {page === 'Process' && (
                <Process
                  key={uid}
                  uids={uids}
                  rev={revision}
                  start={start}
                  masks={masks}
                  setMasks={setMasks}
                  stream={stream}
                  defaults={session.result?.defaults}
                  recipe={recipe}
                  setRecipe={setRecipe}
                  collectionUids={items.map((i) => i.uid)}
                  standards={session.result?.standards || {}}
                  notify={notify}
                  add={(u) => {
                    if (items.length >= 32 && !items.some((i) => i.uid === u)) {
                      notify(
                        'Collection is full (32 scans). Remove entries before adding another.',
                      );
                      return;
                    }
                    setItems((list) =>
                      list.some((i) => i.uid === u)
                        ? list
                        : [...list, { uid: u, label: u, pin: false }],
                    );
                    changePage('Collection');
                  }}
                />
              )}
              {page === 'Compare I(q)' && <IqCompare uids={uids} rev={`${revision}:${linkRev}`} start={start} job={job} recipe={recipe} notify={notify} changed={() => setLinkRev((n) => n + 1)} />}
              {page === 'Export' && (
                <>
                  <Export uids={uids} stream={stream} notify={notify} />
                  {BEAMLINE_BUILD && <TiledExport uids={uids} start={start} rev={revision} busy={job?.state === 'running'} />}
                </>
              )}
              {page === 'Published reductions' && (
                <Published key={uid} uid={uid} revisions={publications} signedIn={Boolean(session.result?.user)} />
              )}
            </>
          )}
        </Guard>
        </main>}
        {inspect && !control && (
          <aside>
            <h2>Run inspector</h2>
            <code>{uid || 'No scan selected'}</code>
            {Object.entries(meta.result?.metadata || {}).map(([k, v]) => (
              <Tree key={uid + k} name={k} value={v} />
            ))}
          </aside>
        )}
      </div>
    </>
  );
}

function App() {
  const [unlocked, set] = useState(false),
    [password, pw] = useState(''),
    [error, fail] = useState(''),
    [busy, setBusy] = useState(false);
  useEffect(() => {
    if (unlocked) return;
    return onUnlock((key) => {
      sessionStorage.setItem('smi.local', key);
      request('unlock').then(() => set(true)).catch(() => sessionStorage.removeItem('smi.local'));
    });
  }, [unlocked]);
  useEffect(() => {
    const unlock = () => request('unlock').then(() => set(true));
    (async () => {
      if (sessionStorage.getItem('smi.local') && (await unlock().then(() => true, () => false))) return;
      sessionStorage.removeItem('smi.local'); // a key from before a password change
      if (await findKey()) await unlock().catch(() => sessionStorage.removeItem('smi.local'));
    })();
  }, []);
  useEffect(() => {
    if (unlocked) {
      sessionStorage.setItem('smi.unlocked', 'yes');
      sessionStorage.removeItem('smi.locked');
    } else sessionStorage.removeItem('smi.unlocked');
  }, [unlocked]);
  if (unlocked)
    return (
      <Workspace
        lock={() => {
          sessionStorage.removeItem('smi.local');
          sessionStorage.setItem('smi.locked', 'yes');
          set(false);
        }}
      />
    );
  return (
    <main>
      <WorkspaceModes current="Analysis" />
      <h1>SMI Finch · Analysis</h1>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          sessionStorage.setItem('smi.local', password.trim());
          setBusy(true);
          try {
            await request('unlock');
            pw('');
            fail('');
            shareUnlock();
            set(true);
          } catch (err) {
            sessionStorage.removeItem('smi.local');
            fail(err.message);
          } finally {
            setBusy(false);
          }
        }}
      >
        <label>
          Workstation password{' '}
          <input type="password" required value={password} onChange={(e) => pw(e.target.value)} />
        </label>
        <button disabled={busy}>{busy ? 'Unlocking…' : 'Unlock'}</button>
        <ErrorText value={error} />
      </form>
    </main>
  );
}
createRoot(document.getElementById('root')).render(<Guard><App /></Guard>);
