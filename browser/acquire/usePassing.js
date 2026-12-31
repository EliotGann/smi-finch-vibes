import { useEffect, useState } from 'react';

// A message about something just done. It goes away by itself, before it is about something else.
export function usePassing(seconds = 20) {
  const [text, setText] = useState('');
  useEffect(() => {
    if (!text) return undefined;
    const timer = setTimeout(() => setText(''), seconds * 1000);
    return () => clearTimeout(timer);
  }, [text]); // eslint-disable-line react-hooks/exhaustive-deps
  return [text, setText];
}
