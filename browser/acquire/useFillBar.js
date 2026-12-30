import { useEffect, useState } from 'react';
import { hasPosition } from './sampleData';

const numeric = (value) => Number.isFinite(typeof value === 'string' ? parseFloat(value) : value) && value !== '';

// Columns of the spreadsheet that can say where on the bar a sample sits: numbers on at least two placed samples.
export function slotColumns(list) {
  const placed = list.filter(hasPosition), names = [...new Set(list.flatMap((s) => Object.keys(s.md?.columns || {})))];
  return names.filter((c) => placed.filter((s) => numeric(s.md?.columns?.[c])).length >= 2 && list.every((s) => !(c in (s.md?.columns || {})) || numeric(s.md.columns[c])));
}

// Positions for the rest of the bar from two placed samples, and a step to the next one. The server works them out
// and checks them against the stage limits; nothing here decides what is allowed.
export function useFillBar({ request, samples = [], mounted, enabled, accept, notify }) {
  const list = mounted ? samples.filter((s) => s.holder_id === mounted) : [];
  const placed = list.filter(hasPosition), ready = Boolean(enabled && placed.length >= 2 && placed.length < list.length);
  const columns = slotColumns(list), auto = columns.find((c) => /slot|position|place/i.test(c)) || '';
  const [chosen, setChosen] = useState(null), [spacing, setSpacing] = useState({}), [notice, setNotice] = useState(''), [busy, setBusy] = useState(false);
  const slot = chosen ?? auto;
  useEffect(() => setNotice(''), [placed.length]); // it was about the sample placed since then
  useEffect(() => {
    setChosen(null);
    setSpacing({});
  }, [mounted]);
  const given = Object.fromEntries(Object.entries(spacing).filter(([, v]) => numeric(v)).map(([k, v]) => [k, parseFloat(v)]));
  const call = async (extra) => (await request('fill-bar', undefined, 'POST', { holder_id: mounted, spacing: given, slot: slot || null, ...extra })).json();
  return {
    ready, list, columns, slot, setSlot: setChosen, spacing, setSpacing, notice, setNotice, busy, call,
    async next() {
      notify('');
      setNotice('');
      try {
        await call({ next: true });
      } catch (err) {
        setNotice(err.message);
      }
    },
    flagged: list.filter((s) => s.md?.to_confirm),
    async run(task) {
      setBusy(true);
      setNotice('');
      try {
        const reply = await task();
        if (reply?.catalogue) accept(reply.catalogue);
        return reply;
      } catch (err) {
        setNotice(err.message);
        return null;
      } finally {
        setBusy(false);
      }
    },
  };
}
