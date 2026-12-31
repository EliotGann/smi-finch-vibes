import { useEffect, useState } from 'react';

// "Look at the first sample of each bar on the camera before it is measured": on by itself once bars were put in by hand (ticked in the garage list), until it is switched.
const read = (key) => { try { return JSON.parse(localStorage.getItem(key)); } catch { return null; } };

export function useCheckFirst() {
  const [, redo] = useState(0);
  useEffect(() => {
    const again = () => redo((n) => n + 1);
    window.addEventListener('smi:garage', again);
    return () => window.removeEventListener('smi:garage', again);
  }, []);
  const hand = Object.values(read('smi.garage') || {}).some(Boolean), picked = read('smi.checkfirst');
  return [picked ?? hand, (value) => { localStorage.setItem('smi.checkfirst', JSON.stringify(value)); window.dispatchEvent(new Event('smi:garage')); }, hand];
}
