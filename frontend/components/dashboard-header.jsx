import { Bell, Check } from "lucide-react";

export default function DashboardHeader() {
  return (
    <header className="dashboard-header" id="top">
      <div className="mobile-brand">
        <span className="brand-mark brand-mark-small" aria-hidden="true">
          <Check size={18} strokeWidth={3} />
        </span>
        <span>Called It</span>
      </div>

      <div className="header-copy">
        <h1>Prediction Dashboard</h1>
        <p>
          Log your esports calls, stress-test your reasoning, and track your
          calibration over time.
        </p>
      </div>

      <div className="header-profile">
        <button
          className="icon-button notification-button"
          type="button"
          aria-label="Notifications"
          title="No new notifications"
        >
          <Bell size={17} />
          <span className="notification-dot" aria-hidden="true" />
        </button>
        <span className="header-divider" aria-hidden="true" />
        <span className="avatar" aria-hidden="true">AM</span>
        <span className="header-name">Alex Mercer</span>
      </div>
    </header>
  );
}
