import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { hasPosition } from './sampleData';

const NONE = { a: null, b: null, plan: null, near: null, shift: null, looked: null, checking: false, notice: '', done: '', surface: null };

// Finding the bar that has a photo on the camera: two clicks at its corners turn the places marked on the photo into positions.
// The server works everything out and checks it; nothing here decides what is allowed.
export function useFindBar({ request, bookmarks, state, scope, ready, goTo, accept }) {
  const { mounted, holders = [], samples = [] } = bookmarks;
  const [info, setInfo] = useState(null), [open, setOpen] = useState(false), [busy, setBusy] = useState(false), [replace, setReplace] = useState(false);
  const [now, setNow] = useState(NONE);
  const set = useCallback((change) => setNow((was) => ({ ...was, ...change })), []);
  const holder = holders.find((h) => h.id === mounted);
  const camera = scope?.matrix && { matrix: scope.matrix, huber_matrix: scope.huber_matrix || null };
  const latest = useRef({});
  latest.current = { camera, mounted };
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
  const why = !state?.bookmarks_enabled ? 'Start Finch with --bookmarks.' : !mounted ? 'Say which bar is on the stage first.'
    : !info ? '' : !info.has ? `${holder?.name} has no photo yet. Samples, Samples from a photo….`
      : !(marks?.a && marks?.b && marks?.length) ? 'Its photo needs both corners and the length of the bar.' : !named ? 'No sample is marked on its photo.' : '';
  const step = !now.a ? 'a' : !now.b ? 'b' : 'review';
  const body = (extra) => ({ holder_id: mounted, camera, ...extra });
  const send = (extra) => request('bar-photo', undefined, 'POST', body(extra)).then((r) => r.json());

  const key = JSON.stringify([open, now.a, now.b, now.shift, now.looked?.pose, camera]);
  useEffect(() => {
    if (!open || !now.a || !now.b || !camera) return undefined;
    let current = true;
    send({ op: 'plan', a_pose: now.a, b_pose: now.b, shift: now.shift, looked: now.looked }).then(
      (plan) => current && set({ plan }), (err) => current && set({ plan: { ok: false, problems: [err.message], rows: [], notes: [], warnings: [] } }));
    return () => { current = false; };
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps

  const flagged = (plan) => (plan?.rows || []).filter((r) => samples.some((s) => s.holder_id === mounted && s.name.toLowerCase() === r.name.toLowerCase() && hasPosition(s) && !s.md.to_confirm));
  const planned = useMemo(() => (open ? [
    ...(now.plan?.rows || []).filter((r) => r.ok).map((r) => ({ id: `photo:${r.id}`, name: r.name, holder_id: mounted, nominal: { frame: 'lab', ...r.pose }, md: { to_confirm: true } })),
    ...[['corner A', now.a], ['corner B', now.b]].filter(([, p]) => p).map(([name, p]) => ({ id: `corner:${name}`, name, holder_id: mounted, nominal: { frame: 'lab', ...p }, md: {} })),
  ] : []), [open, now.plan, now.a, now.b, mounted]);
  const listening = open && (step !== 'review' || now.checking);
  const hint = step === 'a' ? 'Click corner A of the bar in the picture.' : step === 'b' ? 'Click corner B of the bar in the picture.'
    : now.checking ? 'Click the middle of the sample in the picture, or press It is in the beam.' : 'Press Go to the sample to look at one, or Click the corners again.';

  return {
    info, open, why, step, now, set, holder, planned, listening, hint, busy, replace, setReplace, camera, kept: flagged(now.plan),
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
      setNow({ ...NONE, notice: 'Click corner A again.' });
    },
    async click(p, cam) {
      set({ notice: '' });
      try {
        const pose = await (await request('click-position?' + new URLSearchParams({ x: p.x, y: p.y, width: p.width, height: p.height, camera: cam }))).json();
        if (cam === 'top') {
          if (now.a) set({ surface: pose.piezo_z, a: { ...now.a, piezo_z: pose.piezo_z }, ...(now.b ? { b: { ...now.b, piezo_z: pose.piezo_z } } : {}), notice: `Z is ${Math.round(pose.piezo_z)} µm at both corners.` });
          else set({ surface: pose.piezo_z, notice: 'Click corner A in the camera picture first; Z follows.' });
        } else if (step === 'a') set({ a: pose, near: null, ...(now.surface !== null ? { a: { ...pose, piezo_z: now.surface } } : {}) });
        else if (step === 'b') set({ b: now.surface !== null ? { ...pose, piezo_z: now.surface } : pose, near: null });
        else if (now.checking) {
          const id = now.plan?.check;
          set({ looked: { id, pose }, checking: false });
        }
      } catch (err) {
        set({ notice: err.message });
      }
    },
    async near(end, side) {
      set({ notice: '' });
      try {
        const found = await send({ op: 'near', end, a_pose: now.a });
        const pose = found.pose || found.candidates?.find((c) => c.side === side)?.pose;
        if (pose) {
          await goTo(pose);
          set({ near: null });
        } else set({ near: found.candidates ? found : null, notice: found.why });
      } catch (err) {
        set({ notice: err.message });
      }
    },
    async check() {
      const row = now.plan?.rows.find((r) => r.id === now.plan.check);
      if (!row) return;
      set({ notice: '', looked: null });
      try {
        await goTo(row.pose);
        set({ checking: true });
      } catch (err) {
        set({ notice: err.message });
      }
    },
    async fill() {
      setBusy(true);
      set({ notice: '' });
      try {
        const reply = await send({ op: 'fill', a_pose: now.a, b_pose: now.b, shift: now.shift, looked: now.looked, overwrite: replace });
        accept(reply.catalogue);
        const bits = [`${reply.placed + reply.added} places filled in, to be confirmed`, reply.kept.length && `${reply.kept.length} confirmed kept`,
          reply.skipped.length && reply.skipped.join('; '), reply.unreachable.length && `${reply.unreachable.length} out of reach: ${reply.unreachable.join(', ')}`].filter(Boolean);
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
