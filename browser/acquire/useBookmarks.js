import { useCallback, useEffect, useRef, useState } from 'react';

// All shared samples, watched for changes made elsewhere. An edit answers with the new list, so what
// the user did shows at once and nothing is cleared while it loads.
export function useBookmarks(request) {
  const [catalogue, setCatalogue] = useState({}), [error, setError] = useState('');
  const seen = useRef({}), poll = useRef(null);
  const accept = useCallback((next) => {
    const old = seen.current;
    if (next.session === old.session && next.number < old.number) return; // overtaken by an edit
    if (next.samples) seen.current = { session: next.session, number: next.number };
    setCatalogue((now) => (next.samples ? next : now.proposal === next.proposal ? now : { ...now, proposal: next.proposal }));
    setError('');
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    let timer;
    async function look(fresh = false) {
      clearTimeout(timer);
      try {
        const query = new URLSearchParams({ ...seen.current, ...(fresh ? { fresh: 1 } : {}) });
        accept(await (await request(`bookmarks?${query}`, controller.signal)).json());
      } catch (err) {
        if (!controller.signal.aborted) setError(err.message);
      }
      if (controller.signal.aborted) return;
      clearTimeout(timer);
      timer = setTimeout(look, 4000);
    }
    poll.current = look;
    look();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [request, accept]);
  const edit = useCallback(async (spec) => {
    const { catalogue: next, ...reply } = await (await request('bookmark', undefined, 'POST', spec)).json();
    accept(next);
    return reply;
  }, [request, accept]);
  return { ...catalogue, error, edit, accept, refresh: () => poll.current?.(true) };
}
