import { useEffect, useState } from 'react';

// State that survives a reload, like the Measure settings: kept in this browser under `key`.
export function usePersisted(key, initial) {
  const [value, setValue] = useState(() => {
    try {
      const kept = JSON.parse(localStorage.getItem(key));
      if (kept !== null) return kept;
    } catch { /* an unreadable value is as good as none */ }
    return typeof initial === 'function' ? initial() : initial;
  });
  useEffect(() => localStorage.setItem(key, JSON.stringify(value)), [key, value]);
  return [value, setValue];
}
