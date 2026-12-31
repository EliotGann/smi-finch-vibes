import { useEffect, useState } from 'react';

// Whose samples these are: a group or a person, typed by the users. It is kept in this browser, and it asks before something of others' is changed by accident.
// It is not a security feature: anybody can type any name.
const NAME = 'smi.ours', ONLY = 'smi.ours.only';

export const readOurs = () => ({ name: localStorage.getItem(NAME) || '', only: localStorage.getItem(ONLY) === '1' });
export const sameOwner = (a, b) => (a || '').trim().toLowerCase() === (b || '').trim().toLowerCase();
export const foreign = (sample, ours = readOurs().name) => Boolean(ours && sample.md?.owner && !sameOwner(sample.md.owner, ours));

export function setOurs(change) {
  if ('name' in change) localStorage.setItem(NAME, change.name.trim());
  if ('only' in change) localStorage.setItem(ONLY, change.only ? '1' : '0');
  window.dispatchEvent(new Event('smi:ours'));
}

export function useOurs() {
  const [now, setNow] = useState(readOurs);
  useEffect(() => {
    const again = () => setNow(readOurs());
    window.addEventListener('smi:ours', again);
    return () => window.removeEventListener('smi:ours', again);
  }, []);
  return now;
}

// "Ortiz (35), Chen (2)": the owners other than ours in a list, with how many each has.
export function othersIn(list, ownerOf = (s) => s.md?.owner) {
  const { name } = readOurs(), found = {};
  if (!name) return '';
  list.forEach((s) => { const o = ownerOf(s); if (o && !sameOwner(o, name)) found[o] = (found[o] || 0) + 1; });
  return Object.entries(found).map(([o, n]) => `${o} (${n})`).join(', ');
}

// True to go on. A question only when some of them belong to others, and it says whose; it is meant against accidents.
export function askOthers(list, what, ownerOf) {
  const who = othersIn(list, ownerOf);
  return !who || window.confirm(`${what}\n\nSome of these are not ours: ${who}. Finch asks so that it does not happen by accident.`);
}
