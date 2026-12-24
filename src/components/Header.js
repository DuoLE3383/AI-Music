import React from 'react';

const VIEWS = [
  { id: 'midi', label: 'MIDI' },
  { id: 'song', label: 'Song Maker' },
  { id: 'audio', label: 'Audio Studio' },
];

const Header = ({ status, view, onViewChange }) => {
  return (
    <header className="app-header">
      <div className="logo-section">
        <div className="logo">REASONABLE<span>R</span></div>
        <nav className="view-tabs" aria-label="Workspace">
          {VIEWS.map(({ id, label }) => (
            <button
              key={id}
              className={`view-tab ${view === id ? 'active' : ''}`}
              aria-current={view === id ? 'page' : undefined}
              onClick={() => onViewChange(id)}
            >
              {label}
            </button>
          ))}
        </nav>
        {view === 'midi' && <div className="status-badge">{status || 'System Ready'}</div>}
      </div>
    </header>
  );
};

export default Header;
