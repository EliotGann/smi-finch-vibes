import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { hasPosition, version } from './sampleData';

const NONE = { p: null, q: null, flip: null, looked: {}, going: null, clicking: null, plan: null, near: null, notice: '', done: '', surface: null };

// Finding the bar that has a photo on the camera: the top corners at its two ends, then a look at three films, then the places are filled in.
// The server works everything out and checks it; nothing here decides what is allowed.
export function useFindBar({ request, bookmarks, state, scope, ready, goTo, accept }) {
  const { mounted, holders = [], samples = [] } = bookmarks;
  const [info, setInfo] = useState(null), [open, setOpen] = useState(false), [busy, setBusy] = useState(false), [replace, setReplace] = useState(false);
  const [now, setNow] = useState(NONE);
  const set = useCallback((change) => setNow((was) => ({ ...was, ...change })), []);
  const holder = holders.find((h) => h.id === mounted);
  const camera = scope?.matrix && { matrix: scope.matrix, huber_matrix: scope.huber_matrix || null };
  const latest = useRef(now);
  latest.current = now;
  useEffect(() => {
    setOpen(false);
    setNow(NONE);
    setInfo(null);
    if (!mounted || !state?.bookmarks_enabled) return undefined;
    let current = true;
    request(`bar-photo?${new URLSearchParams({ holder_id: mounted })}`).then((r) => r.json()).then((found) => current && setInfo(found), () => {});
    return () => { current = false; };
  }, [mounted, state?.bookmarks_enabled, request]);
  const marks = info?.marks, named = marks?.samples?.filter((s) => s.name).length || 0;
  const why = !state?.bookmarks_enabled ? 'Start Finch with --bookmarks.' : !mounted ? 'Say which bar is on the stage first: Sample exchanger, choose the bar under its place.'
    : !info ? '' : !info.has ? `${holder?.name} has no photo yet. Samples, Samples from a photo….`
      : !(marks?.a && marks?.b && marks?.length) ? 'Its photo needs both corners and the length of the bar.' : !named ? 'No sample is marked on its photo.' : '';
  const step = !now.p ? 'first' : !now.q ? 'second' : 'review';
  const body = (extra) => ({ holder_id: mounted, camera, ...extra });
  const send = (extra) => request('bar-photo', undefined, 'POST', body(extra)).then((r) => r.json());
  const answers = Object.values(now.looked);

  const key = JSON.stringify([open, now.p, now.q, now.flip, answers, camera]);
  useEffect(() => {
    if (!open || !now.p || !now.q || !camera) return undefined;
    let current = true;
    send({ op: 'plan', p_pose: now.p, q_pose: now.q, flip: now.flip, looked: answers }).then(
      (plan) => current && set({ plan }), (err) => current && set({ plan: { ok: false, problems: [err.message], rows: [], notes: [], warnings: [], checks: [], check_ids: [] } }));
    return () => { current = false; };
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps

  const flagged = (plan) => (plan?.rows || []).filter((r) => samples.some((s) => s.holder_id === mounted && s.name.toLowerCase() === r.name.toLowerCase() && hasPosition(s) && !s.md.to_confirm));
  const planned = useMemo(() => (open ? [
    ...(now.plan?.rows || []).filter((r) => r.ok).map((r) => ({ id: `photo:${r.id}`, name: r.name, holder_id: mounted, nominal: { frame: 'lab', ...r.pose }, md: { to_confirm: true } })),
    ...[['corner', now.p], ['corner', now.q]].filter(([, p]) => p).map(([name, p], i) => ({ id: `corner:${i}`, name, holder_id: mounted, nominal: { frame: 'lab', ...p }, md: {} })),
  ] : []), [open, now.plan, now.p, now.q, mounted]);
  const listening = open && (step !== 'review' || Boolean(now.clicking));
  const hint = step === 'first' ? 'Click the top corner of one end of the bar in the picture.' : step === 'second' ? 'Click the top corner at the other end of the bar.'
    : now.clicking ? 'Click the middle of the film that is under the mark, or where the mark should be.' : 'Press Go to a film below, to look at it.';

  return {
    bars: holders.length, info, open, why, step, now, set, holder, planned, listening, hint, busy, replace, setReplace, camera, kept: flagged(now.plan), answers,
    start() {
      setNow(NONE);
      setReplace(false);
      setOpen(true);
    },
    close() {
      setOpen(false);
      setNow(NONE);
    },
    again() {
      setNow({ ...NONE, notice: 'Click the corners again.' });
    },
    turn() {
      setNow((was) => ({ ...was, flip: !(was.plan?.flip), looked: {}, going: null, clicking: null }));
    },
    async click(p, cam) {
      set({ notice: '' });
      try {
        const pose = await (await request('click-position?' + new URLSearchParams({ x: p.x, y: p.y, width: p.width, height: p.height, camera: cam }))).json();
        const cur = latest.current;
        if (cam === 'top') {
          set({ surface: pose.piezo_z, ...(cur.p ? { p: { ...cur.p, piezo_z: pose.piezo_z } } : {}), ...(cur.q ? { q: { ...cur.q, piezo_z: pose.piezo_z } } : {}),
            notice: cur.p ? `Z is ${Math.round(pose.piezo_z)} µm at both corners.` : 'Click a corner in the camera picture first; Z follows.' });
        } else if (!cur.p) set({ p: cur.surface !== null ? { ...pose, piezo_z: cur.surface } : pose, near: null, looked: {} });
        else if (!cur.q) set({ q: cur.surface !== null ? { ...pose, piezo_z: cur.surface } : pose, near: null, looked: {} });
        else if (cur.clicking) set({ looked: { ...cur.looked, [cur.clicking]: { id: cur.clicking, answer: 'click', pose } }, clicking: null, going: null });
      } catch (err) {
        set({ notice: err.message });
      }
    },
    async near(which, side) {
      set({ notice: '' });
      try {
        const found = await send({ op: 'near', which, first: now.p });
        const pose = found.pose || found.candidates?.find((c) => c.side === side)?.pose;
        if (pose) {
          await goTo(pose);
          set({ near: null, notice: found.why });
        } else set({ near: found.candidates ? found : null, notice: found.why });
      } catch (err) {
        set({ notice: err.message });
      }
    },
    async look(id) {
      const row = now.plan?.rows.find((r) => r.id === id);
      if (!row) return;
      set({ notice: '', going: null, clicking: null });
      try {
        await goTo(row.base);
        set({ going: id });
      } catch (err) {
        set({ notice: err.message });
      }
    },
    answer(id, answer, extra = {}) {
      setNow((was) => ({ ...was, looked: { ...was.looked, [id]: { id, answer, ...extra } }, going: null, clicking: answer === 'click' ? id : null }));
    },
    forget(id) {
      setNow((was) => ({ ...was, looked: Object.fromEntries(Object.entries(was.looked).filter(([k]) => k !== id)), going: null, clicking: null }));
    },
    async takeAway(names) {
      const found = samples.filter((s) => s.holder_id === mounted && names.some((n) => n.toLowerCase() === s.name.toLowerCase()));
      try {
        await bookmarks.edit({ op: 'unplace', samples: found.map(version) });
        set({ notice: `${found.length === 1 ? 'The place' : 'The places'} of ${names.join(', ')} taken away.` });
      } catch (err) {
        set({ notice: err.message });
      }
    },
    async fill() {
      setBusy(true);
      set({ notice: '' });
      try {
        const reply = await send({ op: 'fill', p_pose: now.p, q_pose: now.q, flip: now.flip, looked: answers, overwrite: replace });
        accept(reply.catalogue);
        const all = reply.placed + reply.added, bits = [`${all} places filled in${reply.seen ? `: ${reply.seen} seen on the camera, ${all - reply.seen} to be confirmed` : ', to be confirmed'}`, reply.kept.length && `${reply.kept.length} confirmed kept`,
          reply.skipped.length && reply.skipped.join('; '), reply.unreachable.length && `${reply.unreachable.length} out of reach: ${reply.unreachable.join(', ')}`,
          reply.checked < 3 && 'not checked on three films', reply.leftover.length && `${reply.leftover.join(', ')} still ${reply.leftover.length === 1 ? 'has' : 'have'} a place from an earlier fill`].filter(Boolean);
        setNow({ ...NONE, done: `${bits.join('. ')}.` });
        setOpen(false);
        setInfo(await (await request(`bar-photo?${new URLSearchParams({ holder_id: mounted })}`)).json());
      } catch (err) {
        set({ notice: err.message });
      } finally {
        setBusy(false);
      }
    },
  };
}
