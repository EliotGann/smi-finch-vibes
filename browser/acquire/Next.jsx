import React, { useState } from 'react';
import { openWindow } from '../windows';
import { nextStep } from './whatNext';
import { problemsOf } from './Problems';
import { fatesOf, hasPosition, positionState } from './sampleData';
import { markedOnPhoto } from './usePhoto';

const KEY = 'smi.next.hidden';

// One line at the top of a page with what usually comes next. It only leads to the right page; nothing moves or starts.
export default function Next({ page, state, bookmarks, usePoll, navigate, camera, measure }) {
  const [hidden, setHidden] = useState(() => localStorage.getItem(KEY) === '1');
  const [status] = usePoll(hidden ? null : 'beamline-status', 5000);
  function hide(value) {
    localStorage.setItem(KEY, value ? '1' : '');
    setHidden(value);
  }
  if (hidden) return <button className="quiet-link show-next" onClick={() => hide(false)}>Show what comes next</button>;
  if (!state?.connected || !bookmarks.samples || !status) return null;
  const { samples, holders = [], mounted } = bookmarks, fates = fatesOf(state);
  const list = samples.filter((s) => s.holder_id === mounted), placed = list.filter(hasPosition), left = placed.filter((s) => !fates[s.id] && !s.md?.gone);
  const step = nextStep({
    page, idle: state.idle, paused: state.re === 'paused', waiting: state.count ? state.scans || state.count : 0, chamber: status.chamber?.state, samples: samples.length, bar: holders.find((h) => h.id === mounted)?.name,
    listed: list.length, placed: placed.length, unsure: placed.filter((s) => positionState(s) !== 'seen').length, left: left.length, problems: problemsOf(list, state).length, photo: markedOnPhoto(bookmarks.photo, list, hasPosition) });
  if (!step) return null;
  const go = { place: () => camera('place'), find: () => camera('find'), check: () => camera('check'), measure: () => measure(left), analysis: () => openWindow('analysis') }[step.go] || (() => navigate(step.go));
  return <p className="next-step"><b>Next:</b> {step.text}{step.button && <button className="primary" onClick={go}>{step.button}</button>}
    <button className="quiet-link" title="Hides these lines on all pages. They can be shown again in the same place" onClick={() => hide(true)}>Hide</button></p>;
}
