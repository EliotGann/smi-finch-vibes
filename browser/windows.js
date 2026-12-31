// Control and Analysis can share one page or have a window each. Windows of this browser pass scans
// and samples to whichever page shows the other side, however each was opened.
const wanted = new URLSearchParams(window.location.search).get('window');
export const role = BEAMLINE_BUILD && ['control', 'analysis'].includes(wanted) ? wanted : 'both';

const channel = BEAMLINE_BUILD ? new BroadcastChannel('smi-finch') : null;
const KEY = 'smi.local';

// Firefox running as the account that started Finch unlocks by itself, unless it was locked on purpose.
async function claimKey() {
  if (sessionStorage.getItem('smi.locked')) return null;
  const reply = await fetch('/api/claim', { method: 'POST', cache: 'no-store', headers: { 'X-Finch': 'open' } }).catch(() => null);
  return reply?.ok ? (await reply.json()).key : null;
}

// Otherwise a new tab or window takes the key from one that is already unlocked.
export async function findKey() {
  const key = (await claimKey()) || (channel && (await ask('need-key', null, 400)));
  if (key) sessionStorage.setItem(KEY, key);
  return Boolean(key);
}

// Unlocking one window unlocks the others that are waiting for the password.
export function shareUnlock() {
  channel?.postMessage({ type: 'unlocked', id: '', value: sessionStorage.getItem(KEY) });
}
export function onUnlock(run) {
  const listen = ({ data }) => data.type === 'unlocked' && run(data.value);
  channel?.addEventListener('message', listen);
  return () => channel?.removeEventListener('message', listen);
}

// The page says which side it shows, so two pages that hold both sides also find each other.
let showing = role;
export function setShowing(side) {
  showing = side;
}

const handlers = new Map();
channel?.addEventListener('message', ({ data }) => {
  if (data.reply) return;
  if (data.type === 'need-key') {
    const key = window.parent === window && sessionStorage.getItem('smi.unlocked') && sessionStorage.getItem(KEY);
    if (key) channel.postMessage({ reply: data.id, value: key });
  } else if (handlers.has(data.type) && handlers.get(data.type).side === showing) {
    handlers.get(data.type).run(data.value);
    channel.postMessage({ reply: data.id, value: true });
  }
});

function ask(type, value, wait) {
  const id = crypto.randomUUID();
  return new Promise((resolve) => {
    const finish = (answer) => {
      clearTimeout(timer);
      channel.removeEventListener('message', listen);
      resolve(answer);
    };
    const listen = ({ data }) => data.reply === id && finish(data.value);
    const timer = setTimeout(() => finish(null), wait);
    channel.addEventListener('message', listen);
    channel.postMessage({ type, value, id });
  });
}

export function onRequest(side, type, run) {
  handlers.set(type, { side, run });
  return () => handlers.delete(type);
}

// Another window that shows the other side comes first, then this page if it holds both.
async function send(type, value) {
  if (await ask(type, value, 300)) return true;
  if (!handlers.has(type)) return false;
  handlers.get(type).run(value);
  return true;
}

export const windowUrl = (side, hash = '') => `/browser?window=${side}${hash}`;
export const openWindow = (side, hash) => window.open(windowUrl(side, hash), `smi-finch-${side}`, 'popup,width=1600,height=1000');

// `page` opens it somewhere else than Explore, such as Primary for the curve of an alignment.
export async function openRun(uid, page = '') {
  const run = page ? `${uid}@${page}` : uid;
  if (!(await send('open-run', run))) openWindow('analysis', `#run=${encodeURIComponent(run)}`);
}

export async function followScans() {
  if (!(await send('follow', true))) openWindow('analysis', '#follow');
}

export const showSample = (id) => send('show-sample', id);
