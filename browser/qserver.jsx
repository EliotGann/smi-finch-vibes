import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { MutationCache, QueryCache, QueryClient, QueryClientProvider, useQuery, useQueryClient } from '@tanstack/react-query';
import QueueServer from '@/components/QServer/QueueServer';
import { QServerApiProvider } from '@/api/qServerRuntime/QServerApiProvider';
import { qServerQueryRoots, useQueueGetStatusQuery, useQueueOpenEnvironmentMutation, useQueueCloseEnvironmentMutation, useQueueSetAutostartMutation } from '@/api/qServer';
import './queue-layout.css';
import { request } from './ui';
import { Capabilities, QueuePanel, request as acquire, usePoll } from './acquire/app';
import QueueDone from './acquire/QueueDone';
import QueueBars from './acquire/QueueBars';
import GoingHome from './acquire/GoingHome';
import NightCheck from './acquire/NightCheck';
import QueueTable from './acquire/QueueTable';

const client = {};
for (const name of ['getQueue', 'getStatus', 'getQueueHistory', 'getPlansAllowed', 'getDevicesAllowed']) {
  client[name] = (_body, options) => request(`qserver-${name}`, {}, options?.signal);
}
client.getRunsActive = (options) => request('qserver-getRunsActive', {}, options?.signal);
// These two actions have an inline confirmation in the worker toolbar.
client.openEnvironment = () => request('qserver-openEnvironment');
client.closeEnvironment = () => request('qserver-closeEnvironment');
client.setQueueAutostart = (body) => request('qserver-setQueueAutostart', body);

const actions = {
  startQueue: 'Start processing the live queue',
  addQueueItem: 'Add to the live queue', executeQueueItem: 'Execute immediately',
  removeQueueItem: 'Remove the queued item', pauseRE: 'Pause the Run Engine',
  resumeRE: 'Resume the Run Engine', abortRE: 'Abort the running plan',
};
for (const [name, label] of Object.entries(actions)) {
  client[name] = async (input) => {
    const body = name === 'startQueue' ? {} : input ?? {};
    const details = Object.keys(body).length ? `\n${JSON.stringify(body, null, 2)}` : '';
    if (!window.confirm(`${label}?${details}`)) return { success: false, msg: 'Cancelled' };
    return request(`qserver-${name}`, body);
  };
}

// Lines that tell of trouble, and the lines of a traceback after them.
function marked(text) {
  let trace = false;
  const all = text.split('\n');
  return all.map((line, i) => {
    trace = /^Traceback/.test(line) || (trace && /^(\s|$)/.test(line)) || (trace && /^\w*(Error|Exception)\b/.test(line));
    const bad = trace || /\b(error|exception|traceback|failed|failure|critical)\b/i.test(line);
    return <span key={i} className={bad ? 'bad' : /\bwarn(ing)?\b/i.test(line) ? 'warn' : undefined}>{i < all.length - 1 ? line + '\n' : line}</span>;
  });
}

// `big`: the large area staff read while measuring. It follows the end until somebody scrolls up, and again once they are back at the end.
function ConsoleTail({ big }) {
  const queries = useQueryClient();
  const { data, dataUpdatedAt, error } = useQuery({
    queryKey: ['workstation', 'console'],
    queryFn: async ({ signal, queryKey }) => {
      const previous = queries.getQueryData(queryKey);
      const read = (cursor) => request('qserver-getConsoleOutput', { last_msg_uid: cursor }, signal);
      let update = await read(previous?.last_msg_uid ?? 'ALL');
      if (!update.last_msg_uid) throw Error('Restart local-browser to load the live console feed.');
      if (update.cursor_expired) {
        // The HTTP server restarted or our cursor rolled out of its buffer.
        update = await read('ALL');
        return update;
      }
      return { ...update, text: ((previous?.text ?? '') + update.text).slice(-32000),
        last_message_time: update.last_message_time ?? previous?.last_message_time };
    },
    refetchInterval: 2000,
  });
  const [follow, setFollow] = useState(true), [copied, setCopied] = useState(false);
  const output = useRef(null);
  const [height, setHeight] = useState(0);
  useEffect(() => { // at least 45 % of the height of the whole window, which is more than this frame
    if (!big) return undefined;
    const measure = () => setHeight(Math.round(0.45 * (window.parent?.innerHeight || window.innerHeight)));
    measure();
    window.addEventListener('resize', measure);
    return () => window.removeEventListener('resize', measure);
  }, [big]);
  useLayoutEffect(() => {
    if (!follow) return;
    const element = output.current;
    const scrollToEnd = () => { element.scrollTop = element.scrollHeight; };
    scrollToEnd();
    // The tab stays mounted while hidden; also follow when it becomes visible.
    const observer = new ResizeObserver(scrollToEnd);
    observer.observe(element);
    return () => observer.disconnect();
  }, [follow, data?.text]);
  const lines = useMemo(() => marked(data?.text || 'No console output.'), [data?.text]);
  return <div className={`console-tail ${big ? 'big' : ''}`} style={big ? { height: Math.max(height, 320) } : undefined}>
    <div className="console-tools">
      <label><input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} /> Follow latest</label>
      <span>{error ? `Console refresh failed: ${error.message}` : dataUpdatedAt
        ? `Last checked ${new Date(dataUpdatedAt).toLocaleTimeString()} · every 2 s` : 'Connecting…'}</span>
      {data?.last_message_time && <span>Last message: {new Date(data.last_message_time * 1000).toLocaleString()}</span>}
      {big && <button type="button" onClick={async () => { await navigator.clipboard.writeText(data?.text || ''); setCopied(true); setTimeout(() => setCopied(false), 3000); }}>Copy all</button>}
      {copied && <span role="status">Copied.</span>}
    </div>
    <pre ref={output} className="queue-console overflow-auto p-2" tabIndex={0}
      onScroll={big ? (e) => { const el = e.currentTarget; setFollow(el.scrollHeight - el.scrollTop - el.clientHeight < 24); } : undefined}>{lines}</pre>
  </div>;
}

function useWorkstationState() {
  const standalone = window.parent === window;
  const local = usePoll(standalone ? 'state' : null, 2000);
  const [shared, setShared] = useState([null, '', false]);
  useEffect(() => {
    if (standalone) return;
    function receive(event) {
      if (event.origin === window.location.origin && event.source === window.parent && event.data?.type === 'finch:queue-state') {
        setShared([event.data.state, event.data.error, event.data.staff]);
      }
    }
    window.addEventListener('message', receive);
    return () => window.removeEventListener('message', receive);
  }, [standalone]);
  return standalone ? [...local, true] : shared;
}

function Controls() {
  const [snapshot, snapshotError, staff] = useWorkstationState();
  const status = useQueueGetStatusQuery({ refetchInterval: 3000, retry: false });
  const open = useQueueOpenEnvironmentMutation();
  const close = useQueueCloseEnvironmentMutation();
  const autostart = useQueueSetAutostartMutation();
  const queries = useQueryClient();
  const [confirm, setConfirm] = useState(null);
  const [waiting, setWaiting] = useState(null);
  const [notice, setNotice] = useState('');
  const exists = status.data?.worker_environment_exists;
  const manager = status.data?.manager_state;
  const worker = status.data?.worker_environment_state;
  const blocked = open.isPending || close.isPending || waiting ? 'Worker request in progress.'
    : status.data?.lock?.environment ? 'The worker environment is locked.'
    : manager !== 'idle' ? `Manager is ${manager ?? 'unavailable'}.` : '';
  const canOpen = !blocked && exists === false;
  const canClose = !blocked && exists === true && worker === 'idle' &&
    !(status.data?.worker_background_tasks > 0) && status.data?.ip_kernel_state !== 'busy';

  useEffect(() => {
    if ((confirm === 'open' && !canOpen) || (confirm === 'close' && !canClose)) setConfirm(null);
  }, [confirm, canOpen, canClose]);

  useEffect(() => {
    if (!waiting) return;
    if (!status.error && exists === (waiting === 'open') &&
        manager !== 'creating_environment' && manager !== 'closing_environment') {
      setWaiting(null);
      setNotice(`Worker environment ${exists ? 'opened' : 'closed'}.`);
      // The write was acknowledged before the worker finished loading its profile.
      for (const root of [qServerQueryRoots.plansAllowed, qServerQueryRoots.devicesAllowed]) {
        queries.invalidateQueries({ queryKey: root });
      }
    }
  }, [waiting, exists, manager, status.error, queries]);

  useEffect(() => {
    if (!waiting) return;
    const timer = setTimeout(() => {
      setWaiting(null);
      setNotice(`Worker ${waiting} request was accepted but not confirmed. Check status and Console output.`);
    }, 120000);
    return () => clearTimeout(timer);
  }, [waiting]);

  function send(action) {
    setConfirm(null);
    setNotice(`Sending ${action} request…`);
    const mutation = action === 'open' ? open : close;
    mutation.mutate(undefined, {
      onSuccess: (reply) => {
        if (reply?.success !== true) {
          setNotice(reply?.msg || `Worker ${action} was not acknowledged.`);
          return;
        }
        setNotice(`Request accepted; waiting for the worker to ${action}…`);
        setWaiting(action);
      },
      onError: (error) => setNotice(error.message),
    });
  }
  if (status.error) return <p role="alert">{status.error.message}</p>;
  if (!status.data) return <p>Connecting to the SMI QueueServer…</p>;
  const { workstation_target, manager_state, worker_environment_state } = status.data;
  const enabled = status.data.queue_autostart_enabled;
  const known = typeof enabled === 'boolean';
  const unavailable = snapshotError || snapshot?.errors.status || 'Waiting for QueueServer status…';
  const pending = snapshot?.connected ? <>
    {staff && <dl className="queue-status-grid">
      {Object.entries({ Manager: snapshot.manager, Worker: snapshot.environment,
        RunEngine: snapshot.re, 'Steps waiting': snapshot.count, 'Scans waiting': snapshot.scans, Autostart: known ? (enabled ? 'On' : 'Off') : null,
        'Stop after current': snapshot.stop_pending == null ? null : snapshot.stop_pending ? 'Requested' : 'No',
        'On plan failure': snapshot.ignore_failures == null ? null : snapshot.ignore_failures ? 'Continue' : 'Stop',
      }).map(([label, value]) => <React.Fragment key={label}><dt>{label}</dt><dd>{value ?? '—'}</dd></React.Fragment>)}
    </dl>}
    {staff && snapshot.running_item && snapshot.progress?.line && <p className="worker-line">Last message while measuring: <code>{snapshot.progress.line}</code></p>}
    {snapshot.errors.queue ? <p>Pending queue unavailable: {snapshot.errors.queue}</p> : <><NightCheck /><GoingHome request={acquire} /><QueueBars state={snapshot} request={acquire} /><QueueTable state={{ ...snapshot, staff }} request={acquire} /></>}
  </> : <p>{unavailable}</p>;
  const measured = snapshot?.connected ? <>
    <QueueDone state={snapshot} request={acquire} view={window.parent === window ? null : (uid) => window.parent.postMessage({ type: 'finch:open-run', uid }, window.location.origin)} />
  </> : null;

  return <>
    <header className="queue-toolbar">
      {staff ? <p>Live: {workstation_target} · Manager: {manager_state} · Worker: {worker_environment_state}</p>
        : <p>What waits and what was measured. View opens a scan in the Analysis window; the names of its images and its proposal are there too.</p>}
      {!staff && exists === false && <p role="alert">The worker is closed, so nothing can run. Ask beamline staff to open it.</p>}
      {staff && <><button type="button" role="switch" aria-label="Queue autostart" aria-checked={enabled === true}
        disabled={!known || autostart.isPending || status.data.lock?.environment}
        onClick={() => {
          const prompt = enabled ? 'Disable autostart for the shared queue? This does not stop a running plan.'
            : 'Enable autostart for the shared queue? Pending items and items from other clients may start automatically.';
          if (window.confirm(prompt)) autostart.mutate({ enable: !enabled });
        }}>
        Queue autostart: {autostart.isPending ? 'Updating…' : !known ? 'Unavailable' : enabled ? 'On' : 'Off'}
      </button>
      <div role="group" aria-label="Worker environment">
        <button disabled={!canOpen} title={blocked || (exists ? 'Worker is already open.' : 'Open the worker.')}
          onClick={() => setConfirm('open')}>Open worker environment</button>
        <button disabled={!canClose} title={blocked || (!exists ? 'Worker is already closed.' : !canClose ? 'Worker is busy.' : 'Close the idle worker.')}
          className="risky" onClick={() => window.confirm('Close the worker? Nothing can run until it is opened again, which takes about a minute.') && send('close')}>Close worker environment</button>
        {confirm && <>
          <button disabled={confirm === 'open' ? !canOpen : !canClose} onClick={() => send(confirm)}>Confirm {confirm}</button>
          <button onClick={() => setConfirm(null)}>Cancel</button>
        </>}
      </div></>}
      {notice && <p role="status">{notice}</p>}
    </header>
    <QueueServer className={staff ? 'queue-layout' : 'queue-layout simple'} autoOpenEnvironment={false}
      hiddenPanels={staff ? ['Queue', 'History'] : ['Add Item', 'Queue', 'History', 'Settings']}
      onOpenRun={window.parent === window ? undefined
        : uid => window.parent.postMessage({ type: 'finch:open-run', uid }, window.location.origin)}
      detailTabs={{
      addItemIntro: <p className="queue-intro">Building a scan? <a href="/browser#experiment" target="_top"
        onClick={event => {
          if (window.parent === window || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
          event.preventDefault();
          window.parent.postMessage('finch:open-experiment', window.location.origin);
        }}>Open the Experiment scan builder</a></p>,
      runEngine: <div className="engine-console">
        {staff && <div className="queue-details">{snapshot?.connected ? <QueuePanel state={snapshot} staff={staff} /> : <p>{unavailable}</p>}</div>}
        {staff ? <>
          <div className="queue-details">{pending}</div>
          <h2>Messages while measuring</h2><ConsoleTail big />
          <div className="queue-details">{measured}</div>
        </> : <>
          <div className="queue-details">{pending}{measured}</div>
          <details><summary>Messages while measuring</summary><ConsoleTail /></details>
        </>}
      </div>,
      settingsFooter: <div className="queue-details"><Capabilities caps={snapshot?.capabilities} /></div>,
    }} />
  </>;
}

function QueuePage() {
  const [message, setMessage] = useState('');
  const [queries] = useState(() => new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    queryCache: new QueryCache({
      onError: (error, query) => setMessage(`${query.queryKey[1]}: ${error.message}`),
    }),
    mutationCache: new MutationCache({
      onError: (error) => setMessage(error.message),
      onSuccess: (reply) => setMessage(reply?.success === false ? reply.msg : ''),
    }),
  }));
  return <QueryClientProvider client={queries}>
    <QServerApiProvider client={client}>
      {message && <p role="alert">{message} <button onClick={() => setMessage('')}>Dismiss</button></p>}
      <Controls />
    </QServerApiProvider>
  </QueryClientProvider>;
}

createRoot(document.getElementById('root')).render(<QueuePage />);
