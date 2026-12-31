import {
  BarChart3,
  CheckCircle2,
  Clock3,
  Gamepad2,
  Trophy,
  XCircle,
} from "lucide-react";

export default function StatsOverview({ stats, isLoading }) {
  const finished = stats ? stats.right + stats.wrong : 0;
  const accuracy = stats?.accuracy ?? 0;
  const accuracyWidth = Math.max(0, Math.min(100, accuracy));

  return (
    <section className="overview-section" aria-labelledby="overview-title">
      <div className="section-heading overview-heading">
        <h2 id="overview-title">
          <Gamepad2 size={19} aria-hidden="true" />
          Performance Overview
        </h2>
        <span className="season-chip">SEASON 01 <span aria-hidden="true">•</span> CALIBRATION</span>
      </div>

      <div className="stats-grid">
        <StatCard
          label="Total"
          value={stats?.total}
          footnote="All logged"
          icon={BarChart3}
          tone="violet"
          isLoading={isLoading}
        />
        <StatCard
          label="Pending"
          value={stats?.pending}
          footnote="Awaiting check"
          icon={Clock3}
          tone="amber"
          isLoading={isLoading}
        />
        <StatCard
          label="Correct"
          value={stats?.right}
          footnote="Called right"
          icon={CheckCircle2}
          tone="green"
          isLoading={isLoading}
        />
        <StatCard
          label="Incorrect"
          value={stats?.wrong}
          footnote="Missed calls"
          icon={XCircle}
          tone="red"
          isLoading={isLoading}
        />

        <article className="stat-card accuracy-card">
          <div className="accuracy-topline">
            <span className="stat-label">Prediction Accuracy</span>
            <span className="calibrated-chip">
              <Trophy size={12} aria-hidden="true" />
              {finished ? "Calibrated" : "Building record"}
            </span>
          </div>
          <div className="accuracy-value-line">
            <strong>{isLoading || !stats ? "—" : `${accuracy.toFixed(1)}%`}</strong>
            <span className="mono-meta">
              {isLoading || !stats
                ? "Loading"
                : `${stats.right} / ${finished} finished`}
            </span>
          </div>
          <div
            className="accuracy-track"
            role="progressbar"
            aria-label="Prediction accuracy"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={isLoading ? 0 : accuracyWidth}
          >
            <span
              className="accuracy-fill"
              style={{ width: isLoading ? "0%" : `${accuracyWidth}%` }}
            />
          </div>
          <div className="accuracy-caption">
            <span>
              {finished
                ? "Correct vs. finished predictions"
                : "No finished predictions yet"}
            </span>
            <span className="mono-meta">
              {stats ? `${stats.right} Right  •  ${stats.wrong} Wrong` : ""}
            </span>
          </div>
          {!isLoading && stats && finished === 0 ? (
            <span className="accuracy-empty-note">
              Accuracy appears when a prediction is marked right or wrong.
            </span>
          ) : null}
        </article>
      </div>
    </section>
  );
}

function StatCard({ label, value, footnote, icon: Icon, tone, isLoading }) {
  return (
    <article className={`stat-card compact-stat tone-${tone}`}>
      <div className="stat-topline">
        <span className="stat-label">{label}</span>
        <Icon size={16} aria-hidden="true" />
      </div>
      <strong className="stat-value">
        {isLoading || value === undefined ? "—" : value}
      </strong>
      <span className="stat-footnote">{footnote}</span>
    </article>
  );
}
