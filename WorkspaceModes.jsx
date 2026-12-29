import React from 'react';

export default function WorkspaceModes({ current, change }) {
  return (
    <nav className="workspace-modes" aria-label="Workspace mode">
      {(BEAMLINE_BUILD && change ? ['Control', 'Analysis'] : ['Analysis']).map(name =>
        name === current ? (
          <strong key={name} aria-current="page">
            {name}
          </strong>
        ) : (
          <a key={name} href={`/browser?window=${name.toLowerCase()}`} title="Middle-click for its own tab"
            onClick={event => {
              if (event.ctrlKey || event.metaKey || event.shiftKey) return;
              event.preventDefault();
              change(name);
            }}>
            {name}
          </a>
        ),
      )}
    </nav>
  );
}
