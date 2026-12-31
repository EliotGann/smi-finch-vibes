import React, { useState } from 'react';

// The queue is at a step that waits for somebody, on whatever page they are.
export default function Go({ item, request }) {
  const [notice, setNotice] = useState(''), [busy, setBusy] = useState(false);
  if (!item?.waits) return null;
  async function go() {
    setBusy(true);
    setNotice('');
    try {
      await request('go', undefined, 'POST', {});
    } catch (err) {
      setNotice(err.message);
    } finally {
      setBusy(false);
    }
  }
  return <div className="go" role="alert"><b>The queue waits for you.</b> {item.what.replace(/^Wait for Go:? ?/, '') || 'Press Go when you are ready.'}
    <button className="primary" disabled={busy} title="The next scan starts about 2 s later" onClick={go}>Go</button>{notice && <span>{notice}</span>}</div>;
}
