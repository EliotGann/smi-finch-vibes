import React, { useEffect, useState } from 'react';

// A small "?" elsewhere in Finch names an entry of the help; the Help page opens it when it is shown.
let asked = '';
const listeners = new Set();

export function askHelp(id) {
  asked = id;
  listeners.forEach((listener) => listener(id));
  window.dispatchEvent(new CustomEvent('finch-help', { detail: id }));
}

export function useAsked() {
  const [id, setId] = useState(asked);
  useEffect(() => {
    listeners.add(setId);
    setId(asked);
    return () => {
      listeners.delete(setId);
      asked = '';
    };
  }, []);
  return id;
}

export function HelpLink({ id, title }) {
  return (
    <button type="button" className="help-link" aria-label={`Help: ${title}`} title={title} onClick={() => askHelp(id)}>
      ?
    </button>
  );
}
