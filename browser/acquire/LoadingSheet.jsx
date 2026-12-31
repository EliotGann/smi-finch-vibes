import React from 'react';
import { MARK_SIDE } from './useMany';

const csv = (rows) => rows.map((r) => r.map((v) => `"${String(v ?? '').replace(/"/g, '""')}"`).join(',')).join('\n');

export function sheetRows(bars) {
  return [['Bar', 'Place', 'Slot', 'Sample'], ...bars.flatMap((b) => b.slots.map((r) => [b.name, b.place || '', r.slot, r.name]))];
}

export function SaveCsv({ bars, name = 'loading-sheet' }) {
  return <button type="button" onClick={() => {
    const link = Object.assign(document.createElement('a'), { href: URL.createObjectURL(new Blob([csv(sheetRows(bars))], { type: 'text/csv' })), download: `${name}.csv` });
    link.click();
    URL.revokeObjectURL(link.href);
  }}>Save as CSV</button>;
}

// To print and take into the lab: one table for each bar, slot by slot, with a box to tick.
export default function LoadingSheet({ bars, title = 'Loading sheet', close }) {
  return <div className="loading-sheet" role="dialog" aria-label={title}>
    <div className="sheet-buttons">
      <button type="button" className="primary" onClick={() => window.print()}>Print</button><SaveCsv bars={bars} />
      <button type="button" onClick={close}>Close</button>
    </div>
    <div className="sheet-pages">
      <h2>{title}</h2>
      <p>Put each bar in the place named, with the marked end to the {MARK_SIDE}. Slot 1 is at the marked end.</p>
      <div className="sheet-bars">{bars.map((b) => <section key={b.name}>
        <h3>{b.name}{b.place ? ` · place ${b.place}` : ''}{b.reversed ? ' · loaded the other way round' : ''}</h3>
        <table><thead><tr><th>Slot</th><th>Sample</th><th>✓</th></tr></thead>
          <tbody>{b.slots.map((r) => <tr key={r.slot} className={r.blank ? 'blank' : r.gone ? 'gone' : ''}><td>{r.slot}</td><td>{r.name}{r.gone ? ' (fell off)' : ''}</td><td>☐</td></tr>)}</tbody></table>
      </section>)}</div>
    </div>
  </div>;
}
