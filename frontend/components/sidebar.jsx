"use client";

import {
  Check,
  LayoutDashboard,
  ListChecks,
  Settings2,
} from "lucide-react";

export default function Sidebar({ pendingCount, onSettingsClick }) {
  return (
    <>
      <aside className="sidebar">
        <div>
          <a className="brand" href="#top" aria-label="Called It dashboard">
            <span className="brand-mark">
              <Check size={23} strokeWidth={3} />
            </span>
            <span className="brand-copy">
              <strong>Called It</strong>
              <span>Predict. Challenge.<br />Prove it.</span>
            </span>
          </a>

          <nav className="sidebar-nav" aria-label="Main navigation">
            <a className="nav-link active" href="#top" aria-current="page">
              <LayoutDashboard size={17} />
              <span>Dashboard</span>
            </a>
            <a className="nav-link" href="#history">
              <ListChecks size={17} />
              <span>Predictions</span>
              {typeof pendingCount === "number" ? (
                <span className="nav-count">{pendingCount}</span>
              ) : null}
            </a>
            <button className="nav-link" type="button" onClick={onSettingsClick}>
              <Settings2 size={17} />
              <span>Settings</span>
            </button>
          </nav>
        </div>

        <UserPlaceholder />
      </aside>

      <nav className="mobile-nav" aria-label="Mobile navigation">
        <a className="mobile-nav-link active" href="#top" aria-current="page">
          <LayoutDashboard size={19} />
          <span>Dashboard</span>
        </a>
        <a className="mobile-nav-link" href="#history">
          <ListChecks size={19} />
          <span>Predictions</span>
        </a>
        <button
          className="mobile-nav-link"
          type="button"
          onClick={onSettingsClick}
        >
          <Settings2 size={19} />
          <span>Settings</span>
        </button>
      </nav>
    </>
  );
}

function UserPlaceholder() {
  return (
    <div className="sidebar-user">
      <span className="avatar avatar-small" aria-hidden="true">AM</span>
      <span className="user-copy">
        <strong>Alex Mercer</strong>
        <span>@amercer</span>
      </span>
    </div>
  );
}
