import { useCallback } from 'react';

// Spreading, turning a bar round, a sample that fell off, bars into places: one request that answers with the new list.
export function useMany(request, bookmarks) {
  const { accept } = bookmarks;
  return useCallback(async (spec) => {
    const { catalogue, ...reply } = await (await request('bars-many', undefined, 'POST', spec)).json();
    accept(catalogue);
    return reply;
  }, [request, accept]);
}

export const some = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
export const MARK_SIDE = 'left'; // the end of a bar that is marked is put to this side in the garage, and is where slot 1 is
