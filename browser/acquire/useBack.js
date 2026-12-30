import { useEffect, useRef, useState } from 'react';

const AXES = ['piezo_x', 'piezo_y', 'piezo_z', 'stage_x', 'stage_y', 'stage_z'];
const KEY = 'smi.back', KEPT = 5, REST_MS = 2500;
const stored = () => { try { return JSON.parse(sessionStorage.getItem(KEY)) || []; } catch { return []; } };
export const apart = (a, b) => AXES.some((k) => Number.isFinite(a?.[k]) && Number.isFinite(b?.[k]) && Math.abs(a[k] - b[k]) > (k.startsWith('piezo') ? 1 : 0.001));

// The last five places where the stage rested while nothing ran, newest first, to go back to. Going back removes the
// place it went to and those newer, so Back again goes one further.
export function useBack(pose, quiet, go) {
  const [trail, setTrail] = useState(stored);
  const memory = useRef({ here: null, returning: null });
  const there = AXES.every((k) => Number.isFinite(pose?.[k])) ? Object.fromEntries(AXES.map((k) => [k, pose[k]])) : null;
  const key = there && AXES.map((k) => Math.round(there[k] * 1000)).join(',');
  useEffect(() => sessionStorage.setItem(KEY, JSON.stringify(trail)), [trail]);
  useEffect(() => {
    if (!there || !quiet) return undefined;
    const timer = setTimeout(() => {
      const m = memory.current;
      if (m.here && apart(m.here, there)) {
        if (m.returning && !apart(m.returning, there)) m.returning = null;
        else setTrail((old) => [{ pose: m.here, at: Date.now() }, ...old.filter((e) => apart(e.pose, m.here))].slice(0, KEPT));
      }
      m.here = there;
    }, REST_MS);
    return () => clearTimeout(timer);
  }, [key, quiet]); // eslint-disable-line react-hooks/exhaustive-deps
  return {
    trail, there,
    async back(i) {
      memory.current.returning = trail[i].pose;
      if (await go(trail[i].pose)) setTrail(trail.slice(i + 1));
      else memory.current.returning = null;
    },
  };
}
