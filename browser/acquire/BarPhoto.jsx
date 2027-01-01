import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { EMPTY, following, kilobytes, shrink } from './photoTools';
import { HelpLink } from '../help/topic';

const TOOLS = [['a', 'Corner A'], ['b', 'Corner B'], ['corners', 'Other corners'], ['samples', 'Samples']];
const id = () => Math.random().toString(36).slice(2, 10);
const mid = ([[x1, y1], [x2, y2]]) => [(x1 + x2) / 2, (y1 + y2) / 2];
const mm = (v, digits = 1) => (v === null || v === undefined ? '' : Number(v).toFixed(digits));

// What to click, drawn: the bar from above with the point that is wanted now in orange.
function Guide({ tool }) {
  const on = (t) => (tool === t ? 'now' : '');
  return <svg className="photo-guide" viewBox="0 0 300 64" role="img" aria-label="A bar with its corners A and B on one long edge, the other two corners and its samples">
    <rect x="20" y="14" width="260" height="36" rx="2" className="bar" />
    {[50, 95, 140, 185, 235].map((x, i) => <rect key={x} x={x - 14} y="22" width={i === 2 ? 24 : 28} height="24" className="film" transform={i === 2 ? `rotate(4 ${x} 34)` : undefined} />)}
    <g className={`pt ${on('a')}`}><circle cx="20" cy="14" r="5" /><text x="6" y="11">A</text></g>
    <g className={`pt ${on('b')}`}><circle cx="280" cy="14" r="5" /><text x="287" y="11">B</text></g>
    <g className={`pt ${on('corners')}`}>{[[20, 50], [280, 50]].map(([x, y]) => <circle key={x} cx={x} cy={y} r="4" />)}</g>
    <g className={`pt ${on('samples')}`}>
      <circle cx="140" cy="34" r="4" /><path d="M126 58h28M126 55v6M154 55v6" />
      <text x="160" y="62">width</text>
    </g>
  </svg>;
}

// The photo with its marks. The view is in photo pixels, so zooming and panning never change a mark; everything drawn is sized in screen pixels.
function PhotoView({ url, size: [W, H], marks, solved, stray, tool, sel, select, put, create, move, resetView }) {
  const box = useRef(null), svg = useRef(null), drag = useRef(null);
  const [dims, setDims] = useState([800, 520]), [view, setView] = useState(null), [rubber, setRubber] = useState(null);
  const h = (v) => v.w * dims[1] / dims[0];
  const fit = useCallback(() => {
    const w = Math.max(W, (H * dims[0]) / dims[1]) * 1.02;
    setView({ x: (W - w) / 2, y: H / 2 - ((w * dims[1]) / dims[0]) / 2, w });
  }, [W, H, dims]);
  const fitBar = useCallback(() => {
    const points = [marks.a, marks.b, ...marks.corners].filter(Boolean);
    if (points.length < 2) return fit();
    const xs = points.map((q) => q[0]), ys = points.map((q) => q[1]);
    const width = Math.max(Math.max(...xs) - Math.min(...xs), (Math.max(...ys) - Math.min(...ys)) * dims[0] / dims[1], 200) * 1.2;
    setView({ x: (Math.min(...xs) + Math.max(...xs)) / 2 - width / 2, y: (Math.min(...ys) + Math.max(...ys)) / 2 - (width * dims[1]) / dims[0] / 2, w: width });
  }, [fit, marks.a, marks.b, marks.corners, dims]);
  useEffect(() => { (marks.a && marks.b ? fitBar : fit)(); }, [url, W, H]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { resetView.current = { whole: fit, bar: fitBar }; });
  useEffect(() => {
    const element = box.current;
    const watch = new ResizeObserver(([entry]) => setDims([entry.contentRect.width, entry.contentRect.height]));
    watch.observe(element);
    return () => watch.disconnect();
  }, []);
  const toPhoto = (e) => {
    const point = svg.current.createSVGPoint();
    point.x = e.clientX;
    point.y = e.clientY;
    const p = point.matrixTransform(svg.current.getScreenCTM().inverse());
    return [p.x, p.y];
  };
  const k = view ? view.w / dims[0] : 1;
  useEffect(() => {
    const element = box.current;
    const wheel = (e) => {
      e.preventDefault();
      const p = toPhoto(e), factor = Math.exp(Math.sign(e.deltaY) * 0.25);
      setView((v) => {
        const w = Math.min(Math.max(v.w * factor, 60), Math.max(W, H) * 3);
        return { x: p[0] - ((p[0] - v.x) * w) / v.w, y: p[1] - ((p[1] - v.y) * w) / v.w, w };
      });
    };
    element.addEventListener('wheel', wheel, { passive: false });
    return () => element.removeEventListener('wheel', wheel);
  }, [W, H]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!view) return <div className="photo-view" ref={box} />;
  const spots = [...(marks.a ? [['a', marks.a]] : []), ...(marks.b ? [['b', marks.b]] : []), ...marks.corners.map((c, i) => [`corner:${i}`, c]), ...marks.samples.map((m) => [`sample:${m.id}`, m.c])];
  const hit = (p) => spots.map(([key, c]) => [key, Math.hypot(c[0] - p[0], c[1] - p[1]) / k]).filter(([, d]) => d < 10).sort((x, y) => x[1] - y[1])[0]?.[0];
  function down(e) {
    if (e.pointerType === 'mouse' && ![0, 1, 2].includes(e.button)) return;
    const p = toPhoto(e), key = e.button === 0 && !e.shiftKey ? hit(p) : null;
    drag.current = { x: e.clientX, y: e.clientY, p, view, key, mode: e.button !== 0 || e.shiftKey ? 'pan' : key ? 'move' : 'draw', moved: false };
    svg.current.setPointerCapture(e.pointerId);
    svg.current.focus({ preventScroll: true });
    if (key?.startsWith('sample:')) select(key.slice(7));
  }
  function moveTo(e) {
    const d = drag.current;
    if (!d) return;
    const far = Math.hypot(e.clientX - d.x, e.clientY - d.y);
    if (far > 4) d.moved = true;
    if (d.mode === 'pan') setView({ ...d.view, x: d.view.x - (e.clientX - d.x) * (d.view.w / dims[0]), y: d.view.y - (e.clientY - d.y) * (d.view.w / dims[0]) });
    else if (d.mode === 'move' && d.moved) {
      move(d.key, toPhoto(e), !d.began);
      d.began = true;
    }
    else if (d.mode === 'draw' && tool === 'samples' && d.moved) setRubber([d.p, toPhoto(e)]);
  }
  function up(e) {
    const d = drag.current;
    drag.current = null;
    setRubber(null);
    if (!d || d.mode !== 'draw' || e.type === 'pointercancel') return;
    if (tool === 'samples') create(d.p, d.moved ? toPhoto(e) : null);
    else put(tool, d.p);
  }
  const px = (n) => n * k;
  const along = marks.samples.map((m) => m.c[0]).sort((x, y) => x - y), crowded = along.some((x, i) => i && (x - along[i - 1]) / k < 62);
  return <div className="photo-view" ref={box}>
    <svg ref={svg} viewBox={`${view.x} ${view.y} ${view.w} ${h(view)}`} aria-label="The photo of the bar" tabIndex={0}
      onPointerDown={down} onPointerMove={moveTo} onPointerUp={up} onPointerCancel={up} onContextMenu={(e) => e.preventDefault()}>
      <image href={url} x="0" y="0" width={W} height={H} />
      {marks.a && marks.b && <g className="bar-line" strokeWidth={px(1.5)}>
        <line x1={marks.a[0]} y1={marks.a[1]} x2={marks.b[0]} y2={marks.b[1]} strokeDasharray={`${px(6)} ${px(4)}`} />
        {marks.corners.length === 2 && <polygon points={[marks.a, marks.b, ...(Math.hypot(...marks.corners[0].map((v, i) => v - marks.b[i])) < Math.hypot(...marks.corners[0].map((v, i) => v - marks.a[i])) ? marks.corners : [...marks.corners].reverse())].map((c) => c.join(',')).join(' ')} />}
      </g>}
      {[['a', marks.a, 'A'], ['b', marks.b, 'B']].map(([key, c, letter]) => c && <g key={key} className={`photo-end ${tool === key ? 'now' : ''}`} transform={`translate(${c})`}>
        <circle r={px(8)} strokeWidth={px(2)} /><path d={`M${px(-14)} 0h${px(28)}M0 ${px(-14)}v${px(28)}`} strokeWidth={px(1.5)} />
        <text x={px(12)} y={px(-10)} fontSize={px(15)}>{letter}</text>
      </g>)}
      {marks.corners.map((c, i) => <g key={i} className="photo-corner" transform={`translate(${c})`}><rect x={px(-5)} y={px(-5)} width={px(10)} height={px(10)} strokeWidth={px(1.5)} /></g>)}
      {marks.samples.map((m) => {
        const c = m.c, picked = m.id === sel, row = solved?.rows.find((r) => r.id === m.id);
        const odd = m.id === stray?.id, label = crowded && !picked && !odd ? m.name.match(/(\d+)\D*$/)?.[1] ?? m.name.slice(-3) : m.name;
        return <g key={m.id} className={`photo-sample ${picked ? 'picked' : ''} ${row && (row.s < -2 || row.s > marks.length + 2) ? 'outside' : ''} ${odd ? 'stray' : ''}`}>
          {m.e && <g strokeWidth={px(2)}><line x1={m.e[0][0]} y1={m.e[0][1]} x2={m.e[1][0]} y2={m.e[1][1]} />
            {m.e.map(([x, y], i) => <circle key={i} cx={x} cy={y} r={px(2.5)} />)}</g>}
          <g transform={`translate(${c})`}>{odd && <circle className="stray-ring" r={px(16)} strokeWidth={px(3)} strokeDasharray={`${px(5)} ${px(4)}`} />}<circle r={px(picked ? 8 : 6)} strokeWidth={px(2)} />
            <text x={px(10)} y={px(-9)} fontSize={px(14)}>{label || '?'}</text></g>
        </g>;
      })}
      {rubber && <line className="rubber" x1={rubber[0][0]} y1={rubber[0][1]} x2={rubber[1][0]} y2={rubber[1][1]} strokeWidth={px(2)} />}
    </svg>
    <div className="photo-zoom" role="group" aria-label="Zoom">
      <button type="button" aria-label="Zoom in" onClick={() => setView((v) => ({ x: v.x + v.w * 0.125, y: v.y + h(v) * 0.125, w: v.w * 0.75 }))}>+</button>
      <button type="button" aria-label="Zoom out" onClick={() => setView((v) => ({ x: v.x - v.w * 0.167, y: v.y - h(v) * 0.167, w: v.w * 1.333 }))}>−</button>
      <button type="button" disabled={!(marks.a && marks.b)} title={marks.a && marks.b ? '' : 'Click both corners first'} onClick={fitBar}>The bar</button>
      <button type="button" onClick={fit}>Whole photo</button>
    </div>
  </div>;
}

const median = (values) => [...values].sort((a, b) => a - b)[Math.floor(values.length / 2)];

// All the names, in order, always in sight: which are marked, which have no film on this bar, and which comes next. A click on a name makes it the next.
function Names({ pool, marks, next, setNext, noFilm, restore, select, pasteNames }) {
  const used = new Map(marks.samples.map((m) => [m.name.toLowerCase(), m.id])), absent = new Set(marks.absent.map((n) => n.toLowerCase()));
  return <div className="photo-names">
    <div className="photo-next">
      <label>Next <input aria-label="Name of the next sample" list="photo-pool" value={next} maxLength={128} onChange={(e) => setNext(e.target.value)} /></label>
      <button disabled={!next.trim() || absent.has(next.trim().toLowerCase())} title={next.trim() ? `${next} is not on this bar: nothing is marked, and the name is skipped` : 'There is no next name'}
        onClick={noFilm}>No film here</button>
    </div>
    <datalist id="photo-pool">{pool.map((n) => <option key={n} value={n} />)}</datalist>
    {pool.length > 0 && <ol className="photo-pool" aria-label="The names, in order">{pool.map((n) => {
      const key = n.toLowerCase(), done = used.has(key), gone = absent.has(key), now = n.toLowerCase() === next.trim().toLowerCase();
      return <li key={n}><button className={`${done ? 'done' : ''} ${gone ? 'gone' : ''} ${now ? 'now' : ''}`} aria-current={now ? 'true' : undefined}
        title={done ? 'Marked: click to select the mark' : gone ? 'No film here: click to bring the name back' : 'Click to make it the next name'}
        onClick={() => (done ? select(used.get(key)) : gone ? restore(n) : setNext(n))}>{done ? '✓' : gone ? '–' : now ? '▶' : ''} {n}</button></li>;
    })}</ol>}
    <details>
      <summary>Names from a list{marks.names.length > 0 && ` (${marks.names.length})`}</summary>
      <textarea aria-label="Paste the names of the samples" rows={3} placeholder="One name on each line, in the order of the bar. Or paste a column from a spreadsheet."
        value={marks.names.join('\n')} onChange={(e) => pasteNames(e.target.value.split(/\r?\n/).map((n) => n.trim()).filter(Boolean))} />
    </details>
  </div>;
}

// The marks in order along the bar, each with a piece of the photo around it, to be read against the writing on the bar.
function NamesFit({ url, size: [W, H], marks, solved, ok, later }) {
  const odd = (solved?.strays || []).filter((x) => x.kept);
  const order = [...marks.samples].sort((a, b) => (solved?.rows.find((r) => r.id === a.id)?.s ?? 0) - (solved?.rows.find((r) => r.id === b.id)?.s ?? 0)), crop = Math.max(60, 12 * (solved?.px_per_mm || 12)), show = 72, k = show / crop; // 12 mm around the middle: the film and what is written beside it
  return <div className="photo-fit" role="group" aria-label="Do the names fit?">
    <b>Look at the writing on the photo next to each film. Do the names fit?</b>
    {odd.map((x) => <small key={x.id} className="warn">{x.text}. You kept it as it is.</small>)}
    <ol>{order.map((m) => <li key={m.id}><span style={{ backgroundImage: `url(${url})`, backgroundSize: `${W * k}px ${H * k}px`, backgroundPosition: `${-(m.c[0] - crop / 2) * k}px ${-(m.c[1] - crop / 2) * k}px` }} /><small>{m.name || '?'}</small></li>)}</ol>
    <div className="actions"><button className="primary" onClick={ok}>Yes, they fit</button><button onClick={later}>Not now</button></div>
  </div>;
}

// One mark that stands far out of line, asked about on the photo itself: keep it, move it or remove it. It asks; it never stops the work.
function Stray({ stray, moving, keep, move, remove }) {
  return <div className="photo-stray" role="group" aria-label="One mark is out of line">
    {moving ? <span>Drag the mark of <b>{stray.name || 'this film'}</b> to the middle of its film.</span> : <span>{stray.text}. Right?</span>}
    <div className="actions">
      <button className="primary" onClick={keep}>Yes, keep it</button>
      {!moving && <button onClick={move}>Move it</button>}
      <button onClick={remove}>Remove the mark</button>
    </div>
  </div>;
}

// A photo of a bar, and the samples marked on it. Everything is saved as it is made and nothing needs the beamline.
export default function BarPhoto({ request, bookmarks, enabled, close }) {
  const { holders = [], samples = [], mounted, edit, proposal } = bookmarks;
  const [holderName, setHolderName] = useState(holders.find((h) => h.id === mounted)?.name ?? holders[0]?.name ?? '');
  const holder = holders.find((h) => h.name === holderName.trim());
  const [info, setInfo] = useState(null), [url, setUrl] = useState(''), [marks, setMarks] = useState(EMPTY);
  const [problem, setProblem] = useState(''), [busy, setBusy] = useState(false), [saved, setSaved] = useState(''), [solved, setSolved] = useState(null), [why, setWhy] = useState('');
  const [tool, setTool] = useState('a'), [sel, setSel] = useState(null), [typed, setTyped] = useState(null), [ask, setAsk] = useState(null), [undone, setUndone] = useState(null), [fitLater, setFitLater] = useState(false), [moving, setMoving] = useState(null);
  const marksRef = useRef(EMPTY), history = useRef([]), resetView = useRef({}), loaded = useRef(null), created = useRef(null);
  const holderId = holder?.id;
  const size = info?.meta?.size;

  const commit = useCallback((change, record = true) => {
    const before = marksRef.current, after = typeof change === 'function' ? change(before) : change;
    if (record) history.current = [...history.current.slice(-99), before];
    marksRef.current = after;
    setMarks(after);
  }, []);
  function undo() {
    const before = history.current.pop();
    if (before) {
      marksRef.current = before;
      setMarks(before);
      setUndone(null);
    }
  }
  useEffect(() => {
    let current = true;
    setInfo(null);
    setUrl('');
    setSolved(null);
    setSel(null);
    setAsk(null);
    loaded.current = null;
    marksRef.current = EMPTY;
    setMarks(EMPTY);
    history.current = [];
    if (!holderId) return undefined;
    (async () => {
      try {
        const found = await (await request(`bar-photo?${new URLSearchParams({ holder_id: holderId })}`)).json();
        if (!current) return;
        setInfo(found);
        marksRef.current = { ...EMPTY, ...(found.marks || {}) };
        setMarks(marksRef.current);
        if (found.has) {
          const blob = await (await request(`bar-photo-image?${new URLSearchParams({ holder_id: holderId })}`)).blob();
          if (!current) return;
          setUrl(URL.createObjectURL(blob));
          setTool(!found.marks?.a ? 'a' : !found.marks?.b ? 'b' : 'samples');
        }
        loaded.current = holderId;
      } catch (err) {
        if (current) setProblem(err.message);
      }
    })();
    return () => { current = false; };
  }, [holderId, request]);
  useEffect(() => () => url && URL.revokeObjectURL(url), [url]);

  useEffect(() => { // saved a moment after the last change, for everyone and for the next time
    if (loaded.current !== holderId || !holderId) return undefined;
    setSaved('Saving…');
    const timer = setTimeout(async () => {
      try {
        await request('bar-photo', undefined, 'POST', { op: 'marks', holder_id: holderId, marks });
        setSaved('Saved');
        setProblem('');
      } catch (err) {
        setSaved('');
        setProblem(err.message);
      }
    }, 700);
    return () => clearTimeout(timer);
  }, [marks]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!url || !marks.a || !marks.b || !marks.length) {
      setSolved(null);
      setWhy(!url ? '' : !marks.a ? 'Click a corner of the bar first.' : !marks.b ? 'Click the corner at the other end.' : 'Give the length of the bar.');
      return undefined;
    }
    let current = true;
    const timer = setTimeout(() => request('bar-photo', undefined, 'POST', { op: 'solve', marks }).then((r) => r.json()).then(
      (reply) => { if (current) { setSolved(reply); setWhy(''); } }, (err) => { if (current) { setSolved(null); setWhy(err.message); } }), 150);
    return () => { current = false; clearTimeout(timer); };
  }, [marks.a, marks.b, marks.corners, marks.length, marks.width, marks.samples, marks.mirrored, url]); // eslint-disable-line react-hooks/exhaustive-deps

  const onBar = samples.filter((s) => s.holder_id === holderId), loose = samples.filter((s) => !s.holder_id && (s.md.proposal || null) === (proposal || null));
  const pool = useMemo(() => {
    const names = marks.names.length ? marks.names : [...onBar, ...loose].map((s) => s.name);
    return [...new Set([...names, ...marks.absent, ...marks.samples.map((m) => m.name).filter(Boolean)])];
  }, [marks.names, marks.absent, marks.samples, samples, holderId]); // eslint-disable-line react-hooks/exhaustive-deps
  const taken = new Set([...marks.samples.map((m) => m.name.toLowerCase()), ...marks.absent.map((n) => n.toLowerCase())]);
  const suggestion = pool.find((n) => !taken.has(n.toLowerCase())) ?? following(marks.samples[marks.samples.length - 1]?.name);
  const nextName = typed ?? suggestion ?? '';
  useEffect(() => setTyped(null), [marks.samples.length, marks.absent.length]);
  const unmarked = pool.filter((n) => !taken.has(n.toLowerCase()));

  // After a click that leaves a gap much wider than the usual spacing: is the name that was offered for it the one that is missing?
  useEffect(() => {
    const made = created.current;
    if (!made || !solved) return;
    const by = new Map(solved.rows.map((r) => [r.id, r.s]));
    const run = marksRef.current.samples.map((m) => by.get(m.id));
    const at = marksRef.current.samples.findIndex((m) => m.id === made.id);
    if (at < 0 || run[at] === undefined) return;
    created.current = null;
    if (!made.offered || at < 3 || run.slice(0, at + 1).some((v) => v === undefined)) return;
    const steps = run.slice(1, at + 1).map((v, i) => Math.abs(v - run[i])), usual = median(steps.slice(0, -1));
    if (usual > 0 && steps[steps.length - 1] > 1.7 * usual) setAsk({ id: made.id, name: marksRef.current.samples[at].name, gap: steps[steps.length - 1], usual });
  }, [solved]);

  async function choose(file) {
    if (!file) return;
    setProblem('');
    if ((marksRef.current.a || marksRef.current.samples.length) && !window.confirm(
      `The new photo replaces the old one and removes the ${marksRef.current.samples.length} marks made on it. The kind, size and names of the bar stay. Continue?`)) return;
    setBusy(true);
    try {
      const name = holderName.trim();
      if (!name) throw Error('Name the bar first, such as Bar 1.');
      let hid = holderId;
      if (!hid) hid = (await edit({ op: 'holder', name })).holder_id;
      const small = await shrink(file);
      const meta = await (await request('bar-photo', undefined, 'POST', { op: 'image', holder_id: hid, data: small.data })).json();
      setInfo({ ...(info || {}), has: true, meta, kinds: info?.kinds || [] });
      setUrl(URL.createObjectURL(small.blob));
      history.current = [];
      const { kind, length, width, names, absent } = marksRef.current;
      marksRef.current = { ...EMPTY, kind, length, width, names, absent };
      setMarks(marksRef.current);
      setSolved(null);
      setAsk(null);
      setTool('a');
      loaded.current = hid;
    } catch (err) {
      setProblem(err.message);
    } finally {
      setBusy(false);
    }
  }
  async function remove() {
    if (!window.confirm(`Remove the photo of ${holderName} and the ${marks.samples.length} marks on it? The kind, size and names of the bar stay.`)) return;
    try {
      await request('bar-photo', undefined, 'POST', { op: 'remove', holder_id: holderId });
      const { kind, length, width, names, absent } = marksRef.current;
      setInfo({ ...info, has: false, meta: null });
      setUrl('');
      setSolved(null);
      commit({ ...EMPTY, kind, length, width, names, absent }, false);
      history.current = [];
    } catch (err) {
      setProblem(err.message);
    }
  }
  function put(kind, p) {
    if (kind === 'a' || kind === 'b') {
      commit((m) => ({ ...m, [kind]: p }));
      if (kind === 'a' && !marksRef.current.b) setTool('b');
      if (kind === 'b') {
        setTool('samples');
        setTimeout(() => resetView.current.bar?.(), 0);
      }
    } else if (kind === 'corners') {
      commit((m) => ({ ...m, corners: m.corners.length >= 2 ? [p] : [...m.corners, p] }));
      if (marksRef.current.corners.length === 2) setTool('samples');
    }
  }
  function create(c, far) {
    const mark = { id: id(), name: nextName.trim(), c: far ? mid([c, far]) : c, e: far ? [c, far] : null };
    created.current = { id: mark.id, offered: typed === null };
    setAsk(null);
    commit((m) => ({ ...m, samples: [...m.samples, mark] }));
    setSel(mark.id);
  }
  function move(key, p, first) {
    commit((m) => {
      const [kind, at] = key.split(':');
      if (kind === 'a' || kind === 'b') return { ...m, [kind]: p };
      if (kind === 'corner') return { ...m, corners: m.corners.map((c, i) => (i === Number(at) ? p : c)) };
      return { ...m, samples: m.samples.map((s) => (s.id !== at ? s : { ...s, c: p, e: s.e ? s.e.map((q) => [q[0] + p[0] - s.c[0], q[1] + p[1] - s.c[1]]) : null })) };
    }, first);
  }
  const rename = (sid, name) => commit((m) => ({ ...m, samples: m.samples.map((s) => (s.id === sid ? { ...s, name } : s)) }), false);
  function erase(sid) {
    const gone = marksRef.current.samples.find((s) => s.id === sid);
    commit((m) => ({ ...m, samples: m.samples.filter((s) => s.id !== sid) }));
    setSel(null);
    setUndone(gone ? `Removed the mark of ${gone.name || 'a sample without a name'}.` : null);
  }
  const noFilm = () => {
    const name = nextName.trim();
    if (name) commit((m) => ({ ...m, absent: [...m.absent, name] }), false);
  };
  const missing = (yes) => {
    if (yes && ask) {
      const left = pool.filter((n) => !taken.has(n.toLowerCase()) && n !== ask.name)[0] ?? following(ask.name);
      commit((m) => ({ ...m, absent: [...m.absent, ask.name], samples: m.samples.map((s) => (s.id === ask.id ? { ...s, name: left } : s)) }));
    }
    setAsk(null);
  };
  function keys(e) {
    if (['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target.tagName)) return;
    const inView = Boolean(e.target.closest?.('.photo-view')), k = e.key, step = e.shiftKey ? 10 : 1, byId = marksRef.current.samples.find((s) => s.id === sel);
    if ((e.ctrlKey || e.metaKey) && k.toLowerCase() === 'z') undo();
    else if (!inView) return;
    else if (k === 'Delete' || k === 'Backspace') sel && erase(sel);
    else if (k === 'Escape') setSel(null);
    else if (k === '0') resetView.current.whole();
    else if (k === 'Tab' && marksRef.current.samples.length) {
      const ordered = [...marksRef.current.samples].sort((a, b) => (solved?.rows.find((r) => r.id === a.id)?.s ?? 0) - (solved?.rows.find((r) => r.id === b.id)?.s ?? 0));
      const at = ordered.findIndex((s) => s.id === sel);
      setSel(ordered[(at + (e.shiftKey ? -1 : 1) + ordered.length) % ordered.length].id);
    } else if (byId && k.startsWith('Arrow')) move(`sample:${byId.id}`, [byId.c[0] + (k === 'ArrowRight' ? step : k === 'ArrowLeft' ? -step : 0), byId.c[1] + (k === 'ArrowDown' ? step : k === 'ArrowUp' ? -step : 0)], true);
    else return;
    e.preventDefault();
  }
  const kinds = info?.kinds || [];
  const kind = (value) => {
    const found = kinds.find((k) => k.name.toLowerCase() === value.trim().toLowerCase());
    commit((m) => ({ ...m, kind: value, ...(found ? { length: found.length, width: found.width ?? m.width } : {}) }), false);
  };
  const number = (key) => (e) => commit((m) => ({ ...m, [key]: Number(e.target.value) > 0 ? Number(e.target.value) : null }), false);
  const instruction = ask ? '' : {
    a: 'Click a corner of the bar. Scroll to zoom in first.',
    b: 'Click the corner at the other end of the same long edge.',
    corners: `If the photo was not taken straight from above: click the other two corners, one at each end (${marks.corners.length} of 2). Needs the width.`,
    samples: `Click the middle of each sample${nextName ? `, next: ${nextName}` : ''}. Drag across one to give its width; drag a mark to move it.`,
  }[tool];
  const bySolved = new Map((solved?.rows || []).map((r) => [r.id, r]));
  const rows = marks.samples.map((m) => ({ ...m, ...(bySolved.get(m.id) || {}), name: m.name }));
  const unnamed = marks.samples.filter((s) => !s.name).length;
  const stray = ask ? null : (solved?.strays || []).find((x) => !x.kept) || null;
  const keepStray = () => commit((m) => ({ ...m, samples: m.samples.map((s) => (s.id === stray.id ? { ...s, kept_at: s.c } : s)) }), false);
  const moveStray = () => {
    setSel(stray.id);
    setTool('samples');
    setMoving(stray.id);
  };
  const allMarked = !stray && marks.samples.length >= 3 && unmarked.length === 0 && Boolean(solved) && !marks.names_ok && !fitLater;
  const barFields = <>
    <fieldset className="photo-bar">
      <legend>The bar</legend>
      <label>Kind<HelpLink id="bar-kind" title="What the kind of a bar is" /> <input aria-label="Kind of bar" list="photo-kinds" value={marks.kind} maxLength={64} placeholder="Name it, to remember its size" onChange={(e) => kind(e.target.value)} /></label>
      <datalist id="photo-kinds">{kinds.map((k) => <option key={k.name} value={k.name} />)}</datalist>
      <div className="photo-size">
        <label>Length <input type="number" step="any" min="0" aria-label="Length of the bar (mm)" value={marks.length ?? ''} onChange={number('length')} /> mm</label>
        <label title="Used to place the samples across the bar, and to straighten a photo taken at an angle">Width <input type="number" step="any" min="0" aria-label="Width of the bar (mm)" value={marks.width ?? ''} onChange={number('width')} /> mm</label>
      </div>
      {!marks.width && <small className="warn">The width of the bar is needed to place the samples across it.</small>}
      <label className="check"><input type="checkbox" checked={marks.mirrored} onChange={(e) => commit((m) => ({ ...m, mirrored: e.target.checked }), false)} /> The photo is a mirror image (front camera)</label>
    </fieldset>
    <Names pool={pool} marks={marks} next={nextName} setNext={setTyped} noFilm={noFilm} select={setSel} pasteNames={(names) => commit((m) => ({ ...m, names }), false)}
      restore={(n) => commit((m) => ({ ...m, absent: m.absent.filter((a) => a.toLowerCase() !== n.toLowerCase()) }), false)} />
  </>;
  return <section className="import-samples bar-photo" aria-label="Samples from a photo" onKeyDown={keys}>
    <div className="actions">
      <b>Samples from a photo</b><HelpLink id="bar-photo" title="How to place samples from a photo" />
      <label>Bar <input aria-label="Bar of the photo" list="photo-bars" value={holderName} maxLength={128} placeholder="Such as: Bar 1" onChange={(e) => setHolderName(e.target.value)} /></label>
      <datalist id="photo-bars">{holders.map((h) => <option key={h.id} value={h.name} />)}</datalist>
      <label className="button"><input type="file" accept="image/*" aria-label="Choose a photo of the bar" disabled={busy || !enabled || !holderName.trim()}
        onChange={(e) => { choose(e.target.files[0]); e.target.value = ''; }} /></label>
      {!holderName.trim() && <small>Name the bar first.</small>}
      {url && <button onClick={remove}>Remove the photo</button>}
      {url && size && <small title="Shrunk in the browser, kept for this bar in Finch and sent nowhere else">{size[0]}×{size[1]} px, {kilobytes(info.meta.bytes)} · {saved || 'Saved'}</small>}
      <button className="close-right" onClick={close}>Close</button>
    </div>
    {!url && <small>Works without the beamline and before the bar is loaded. The photo is shrunk here to at most 2500 px, kept for this bar in Finch and sent nowhere else. JPEG or PNG; take it from straight above the side with the samples, the whole bar in the picture.</small>}
    {problem && <p role="alert">{problem}</p>}
    {!url && holderId && <div className="photo-setup">{barFields}</div>}
    {url && <div className="photo-layout">
      <div className="photo-main">
        <div className="actions photo-tools" role="group" aria-label="What a click does">
          {TOOLS.map(([key, text]) => <button key={key} aria-pressed={tool === key} disabled={key === 'corners' && !(marks.a && marks.b)} title={key === 'corners' && !(marks.a && marks.b) ? 'Click both corners first' : undefined}
            onClick={() => { if (key === 'corners' && marks.corners.length === 2) commit((m) => ({ ...m, corners: [] })); setTool(key); }}>{text}</button>)}
          <button onClick={undo} disabled={!history.current.length}>Undo</button>
          {marks.corners.length > 0 && <button onClick={() => commit((m) => ({ ...m, corners: [] }))}>Remove corners</button>}
        </div>
        <div className="photo-say" role="status">
          {ask ? <><span>Is <b>{ask.name}</b> missing here? The gap before this mark is {ask.gap.toFixed(0)} mm; the usual is {ask.usual.toFixed(0)} mm.</span>
            <button className="primary" onClick={() => missing(true)}>Yes, no film here</button><button onClick={() => missing(false)}>No, it is there</button></>
            : undone ? <span>{undone} <button onClick={undo}>Undo</button></span> : instruction}
        </div>
        <div className="photo-stage">
          <PhotoView url={url} size={size} marks={marks} solved={solved} stray={stray} tool={tool} sel={sel} select={setSel} put={put} create={create} move={move} resetView={resetView} />
          {stray && <Stray stray={stray} moving={moving === stray.id} keep={keepStray} move={moveStray} remove={() => erase(stray.id)} />}
          {allMarked && <NamesFit url={url} size={size} marks={marks} solved={solved} ok={() => commit((m) => ({ ...m, names_ok: true }), false)} later={() => setFitLater(true)} />}
        </div>
        <small>Scroll to zoom; drag with the right button, or with Shift held, to move the view. Keys: Tab next sample, arrows nudge it (Shift: 10 px), Delete, Ctrl+Z, 0 whole photo.</small>
      </div>
      <div className="photo-side">
        <Guide tool={tool} />
        {barFields}
        <div role="status" className="photo-result">
          {why && <small>{why}</small>}
          {solved && <>
            <small>{marks.samples.length} marked along {marks.length} mm{solved.mode === 'corners' ? ', straightened by the corners' : ''}{marks.absent.length ? `; no film at ${marks.absent.join(', ')}` : ''}.</small>
            {solved.warnings.map((w) => <small key={w} role="alert" className="warn">{w}</small>)}
            {(solved.strays || []).filter((x) => x.kept).map((x) => <small key={x.id}>{x.text}. You kept it as it is.</small>)}
          </>}
          {unnamed > 0 && !solved?.warnings.some((w) => /without a name/.test(w)) && <small className="warn">{unnamed} without a name</small>}
        </div>
        <div className="sample-table photo-table"><table>
          <thead><tr><th>Name</th><th title="Millimetres from the first corner along the bar">Along (mm)</th><th title="Across the bar from the edge of the corners: negative is into the bar">Across (mm)</th><th title="How wide the film is">Width (mm)</th><th title="Free distance to the film before it">Gap (mm)<HelpLink id="photo-columns" title="What Along, Across, Width and Gap mean" /></th><th /></tr></thead>
          <tbody>{rows.map((r) => <tr key={r.id} aria-selected={r.id === sel} onClick={() => setSel(r.id)} className={`${r.gap < 0 ? 'overlap' : ''} ${(solved?.strays || []).some((x) => x.id === r.id) ? 'stray' : ''}`}>
            <td><input aria-label={`Name of ${r.name || 'a sample'} (mark ${rows.indexOf(r) + 1})`} list="photo-pool" value={r.name} maxLength={128} onChange={(e) => rename(r.id, e.target.value)} /></td>
            <td>{mm(r.s)}</td><td>{mm(r.t)}</td><td>{mm(r.width)}</td><td title={r.gap === undefined ? '' : 'Between this sample and the one before'}>{mm(r.gap ?? r.pitch)}{r.gap === undefined && r.pitch !== undefined ? '*' : ''}</td>
            <td><button aria-label={`Delete the mark of ${r.name || 'a sample'}`} onClick={(e) => { e.stopPropagation(); erase(r.id); }}>×</button></td></tr>)}</tbody>
        </table>
        {!solved && marks.samples.length > 0 && <small>The distances appear when both corners and the length are given.</small>}
        {rows.some((r) => r.gap === undefined && r.pitch !== undefined) && <small>* distance to the one before, for samples without a width</small>}</div>
        {marks.samples.length > 0 && <small>These places are kept with the photo. At the beamline, <b>Find this bar on the camera</b> on the Camera page turns them into positions.</small>}
      </div>
    </div>}
  </section>;
}
