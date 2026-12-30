import React, { useEffect, useRef, useState } from 'react';

// Children are made, and so their data asked for, only when this place comes near the screen. They then stay.
export default function Visible({ first = false, onSeen, fallback, children }) {
  const [seen, setSeen] = useState(first || !window.IntersectionObserver), node = useRef(null);
  useEffect(() => {
    if (seen) return onSeen?.();
    const watch = new IntersectionObserver(([e]) => e.isIntersecting && setSeen(true), { rootMargin: '300px' });
    watch.observe(node.current);
    return () => watch.disconnect();
  }, [seen]);
  return seen ? children : <div ref={node} className={fallback ? undefined : 'detector-plot not-loaded'}>{fallback || <p>Loads when you scroll here.</p>}</div>;
}
