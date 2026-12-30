import { useEffect, useState } from 'react';

// Guards against accidents, not misuse: anyone may confirm it.
const KEY = 'smi.staffUntil';
const MINUTES = 30;

// `leave` runs before the tools are hidden, and may refuse.
export function useStaff(leave) {
  const [until, setUntil] = useState(() => Number(sessionStorage.getItem(KEY)) || 0);
  const staff = until > Date.now();
  useEffect(() => {
    if (!staff) return;
    const timer = setTimeout(() => setUntil(0), until - Date.now());
    return () => clearTimeout(timer);
  }, [staff, until]);
  // Opening the fast shutter, or 30 more minutes of it, keeps the staff tools as long.
  useEffect(() => {
    const renew = () => start();
    window.addEventListener('smi:staff-renew', renew);
    return () => window.removeEventListener('smi:staff-renew', renew);
  }, []);
  function start() {
    const next = Date.now() + MINUTES * 60000;
    sessionStorage.setItem(KEY, next);
    setUntil(next);
  }
  async function toggle() {
    if (staff) {
      try {
        await leave?.(); // closes the fast shutter if it is held open
      } catch (err) {
        window.alert(`Staff tools stay on: the fast shutter may still be open.\n\n${err.message}`);
        return;
      }
      sessionStorage.setItem(KEY, 0);
      setUntil(0);
      return;
    }
    if (!window.confirm(
      `Are you really beamline staff?\n\nStaff tools unlock options that can be dangerous when used incorrectly, or cost you a long delay of your beam time.\n\nThey hide again after ${MINUTES} minutes.`,
    )) return;
    start();
  }
  return [staff, toggle];
}
