import { useEffect, useState } from 'react';

// What is kept for the bar on the stage: its photo (if any) and the marks made on it, so that pages can say "marked on the photo".
export function usePhoto(request, holderId, enabled) {
  const [info, setInfo] = useState(null);
  useEffect(() => {
    setInfo(null);
    if (!holderId || !enabled) return undefined;
    let current = true, timer;
    const look = () => request(`bar-photo?${new URLSearchParams({ holder_id: holderId })}`).then((r) => r.json()).then((found) => current && setInfo(found), () => {}).finally(() => { if (current) timer = setTimeout(look, 10000); });
    look();
    return () => { current = false; clearTimeout(timer); };
  }, [holderId, enabled, request]);
  return info;
}

// How many of the samples that have no position are marked on the photo of their bar.
export const markedOnPhoto = (info, list, hasPosition) => {
  const names = new Set((info?.has ? info.marks?.samples || [] : []).filter((m) => m.name).map((m) => m.name.toLowerCase()));
  return list.filter((s) => !hasPosition(s) && names.has(s.name.toLowerCase())).length;
};
