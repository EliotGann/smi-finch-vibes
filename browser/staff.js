import { useEffect, useState } from 'react';

// Guards against accidents, not misuse: anyone may confirm it.
const KEY = 'smi.staffUntil';
const MINUTES = 30;

export function useStaff() {
  const [until, setUntil] = useState(() => Number(sessionStorage.getItem(KEY)) || 0);
  const staff = until > Date.now();
  useEffect(() => {
    if (!staff) return;
    const timer = setTimeout(() => setUntil(0), until - Date.now());
    return () => clearTimeout(timer);
  }, [staff, until]);
  function toggle() {
    if (!staff && !window.confirm(
      `Show staff tools? They can close the worker and run any plan. They hide again after ${MINUTES} minutes.`,
    )) return;
    const next = staff ? 0 : Date.now() + MINUTES * 60000;
    sessionStorage.setItem(KEY, next);
    setUntil(next);
  }
  return [staff, toggle];
}
