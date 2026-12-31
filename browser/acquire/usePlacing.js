import { useEffect, useRef, useState } from 'react';
import { hasPosition, poseOf, version } from './sampleData';

const AXES = ['piezo_x', 'piezo_y', 'piezo_z', 'stage_x', 'stage_y', 'stage_z'];
// How far a sample that had a position went when it was placed again, or null for next to nothing.
export function movedBy(old, now) {
  const by = Object.fromEntries(AXES.filter((k) => Number.isFinite(old?.[k]) && Number.isFinite(now?.[k])).map((k) => [k, now[k] - old[k]]).filter(([k, v]) => Math.abs(v) > (k.startsWith('piezo') ? 1 : 0.001)));
  const far = Math.hypot(...['x', 'y'].map((a) => (by[`piezo_${a}`] || 0) / 1000 + (by[`stage_${a}`] || 0)));
  return far > 0.02 ? by : null;
}

// Goes through the samples of the holder on the stage, one Shift+click each. The next name shows at
// once; saving follows in the background, and a refused save brings its sample back.
export function usePlacing({ samples = [], mounted, edit }) {
  const [on, setOn] = useState(true), [cursor, setCursor] = useState(null);
  const [skipped, setSkipped] = useState([]), [saving, setSaving] = useState([]);
  const [problem, setProblem] = useState(''), [moved, setMoved] = useState(null);
  const latest = useRef(samples);
  latest.current = samples;
  useEffect(() => {
    setOn(true);
    setCursor(null);
    setSkipped([]);
    setProblem('');
    setMoved(null);
  }, [mounted]);
  const list = mounted ? samples.filter((s) => s.holder_id === mounted) : [];
  const waiting = (s) => !hasPosition(s) && !saving.includes(s.id);
  const open = list.filter((s) => waiting(s) && !skipped.includes(s.id));
  const target = on ? list.find((s) => s.id === cursor && !saving.includes(s.id)) || open[0] || null : null;
  const at = target ? list.indexOf(target) : list.length;
  const after = () => list.slice(at + 1).find((s) => waiting(s) && !skipped.includes(s.id))?.id || null;

  async function place(where) {
    const { id, name } = target, old = hasPosition(target) ? poseOf(target) : null;
    setMoved(null);
    setCursor(after());
    setSkipped((ids) => ids.filter((i) => i !== id));
    setSaving((ids) => [...ids, id]);
    setProblem('');
    try {
      const pose = await where;
      await edit({ op: 'place', ...version(latest.current.find((s) => s.id === id)), pose });
      const by = old && movedBy(old, pose);
      if (by) setMoved({ id, name, by });
    } catch (err) {
      setProblem(`${name} was not saved. ${err.message}`);
      setCursor(id);
    } finally {
      setSaving((ids) => ids.filter((i) => i !== id));
    }
  }
  const others = moved ? list.filter((s) => s.id !== moved.id && hasPosition(s)) : [];
  return {
    list, target, problem, place,
    moved: others.length ? { ...moved, count: others.length } : null,
    forget: () => setMoved(null),
    async shiftOthers() {
      try {
        await edit({ op: 'shift', samples: others.map(version), by: moved.by });
        setMoved(null);
      } catch (err) {
        setProblem(`Nothing was shifted. ${err.message}`);
      }
    },
    left: list.filter(waiting).length,
    skipped: list.filter((s) => waiting(s) && skipped.includes(s.id)).length,
    choose(id) {
      setOn(true);
      setCursor(id);
      setProblem('');
    },
    back: at > 0 ? () => setCursor(list[at - 1].id) : null,
    skip() {
      if (!hasPosition(target)) setSkipped((ids) => [...ids, target.id]);
      setCursor(after());
    },
    stop() {
      setOn(false);
      setCursor(null);
    },
    resume() {
      setSkipped([]);
      setCursor(null);
      setOn(true);
    },
  };
}
