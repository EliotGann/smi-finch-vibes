import { useEffect, useRef, useState } from 'react';
import { hasPosition, version } from './sampleData';

// Goes through the samples of the holder on the stage, one Shift+click each. The next name shows at
// once; saving follows in the background, and a refused save brings its sample back.
export function usePlacing({ samples = [], mounted, edit }) {
  const [on, setOn] = useState(true), [cursor, setCursor] = useState(null);
  const [skipped, setSkipped] = useState([]), [saving, setSaving] = useState([]);
  const [problem, setProblem] = useState('');
  const latest = useRef(samples);
  latest.current = samples;
  useEffect(() => {
    setOn(true);
    setCursor(null);
    setSkipped([]);
    setProblem('');
  }, [mounted]);
  const list = mounted ? samples.filter((s) => s.holder_id === mounted) : [];
  const waiting = (s) => !hasPosition(s) && !saving.includes(s.id);
  const open = list.filter((s) => waiting(s) && !skipped.includes(s.id));
  const target = on ? list.find((s) => s.id === cursor && !saving.includes(s.id)) || open[0] || null : null;
  const at = target ? list.indexOf(target) : list.length;
  const after = () => list.slice(at + 1).find((s) => waiting(s) && !skipped.includes(s.id))?.id || null;

  async function place(where) {
    const { id, name } = target;
    setCursor(after());
    setSkipped((ids) => ids.filter((i) => i !== id));
    setSaving((ids) => [...ids, id]);
    setProblem('');
    try {
      const pose = await where;
      await edit({ op: 'place', ...version(latest.current.find((s) => s.id === id)), pose });
    } catch (err) {
      setProblem(`${name} was not saved. ${err.message}`);
      setCursor(id);
    } finally {
      setSaving((ids) => ids.filter((i) => i !== id));
    }
  }
  return {
    list, target, problem, place,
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
