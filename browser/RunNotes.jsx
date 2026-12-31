import React from 'react';
import { useData } from './ui';

const at = (seconds) => (Number.isFinite(seconds) ? new Date(seconds * 1000).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : 'time unknown');

// What people noted around a scan: the condition it started with, remarks typed before it and while it ran, and changes of the condition.
export function lines({ condition, before = [], during = [], changes = [] }) {
  const all = [
    ...before.map((r) => ({ ...r, kind: 'remark', where: 'before the scan' })),
    ...during.map((r) => ({ ...r, kind: 'remark', where: 'during the scan' })),
    ...changes.map((c) => ({ ...c, kind: 'condition', where: 'during the scan' })),
  ];
  return all.sort((a, b) => (a.time ?? 0) - (b.time ?? 0));
}

export default function RunNotes({ uid, startDoc, rev }) {
  const { result } = useData(startDoc?.user_notes ? 'notes' : null, { uid }, rev);
  if (!result) return null;
  const { condition } = result, list = lines(result), remarks = list.filter((l) => l.kind === 'remark').length;
  return <details className="run-notes">
    <summary>Notes kept with this scan: {[condition ? `condition ${condition.text}` : 'no condition', remarks ? `${remarks} ${remarks === 1 ? 'remark' : 'remarks'}` : ''].filter(Boolean).join(' · ')}</summary>
    <p>{condition ? <>Condition at the start: <b>{condition.text}</b> <small>(set {at(condition.time)}{condition.who && ` by ${condition.who}`})</small></> : 'No condition was set when it started.'}</p>
    {list.length > 0 && <ul>{list.map((l, i) => <li key={i}><time>{at(l.time)}</time> <b>{l.who || '(no name)'}</b>{' '}
      {l.kind === 'remark' ? <span>{l.text}</span> : <span>{l.text ? <>changed the condition to <b>{l.text}</b></> : 'ended the condition'}</span>}
      {' '}<small>{l.where}</small></li>)}</ul>}
  </details>;
}
