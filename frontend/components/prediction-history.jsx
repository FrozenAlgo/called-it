"use client";

import { useMemo } from "react";
import {
  AlertCircle,
  CheckCircle2,
  CircleDashed,
  CircleX,
  LoaderCircle,
  RefreshCw,
  Sparkles,
  Trash2,
} from "lucide-react";

const filters = [
  { value: "all", label: "All" },
  { value: "pending", label: "Pending" },
  { value: "right", label: "Right" },
  { value: "wrong", label: "Wrong" },
];

export default function PredictionHistory({
  predictions,
  activeFilter,
  onFilterChange,
  isLoading,
  connectionError,
  busyAction,
  onOutcomeChange,
  onDelete,
  onRetry,
}) {
  const filteredPredictions = useMemo(
    () =>
      activeFilter === "all"
        ? predictions
        : predictions.filter((prediction) => prediction.outcome === activeFilter),
    [activeFilter, predictions],
  );

  return (
    <section className="history-section" id="history" aria-labelledby="history-title">
      <div className="history-heading">
        <h2 id="history-title">Prediction History</h2>
        <div className="history-tools">
          <div className="filter-tabs" role="group" aria-label="Filter predictions">
            {filters.map((filter) => (
              <button
                key={filter.value}
                className={`filter-button ${activeFilter === filter.value ? "selected" : ""}`}
                type="button"
                onClick={() => onFilterChange(filter.value)}
                aria-pressed={activeFilter === filter.value}
              >
                {filter.label}
              </button>
            ))}
          </div>
          <span className={`connection-chip ${connectionError ? "connection-offline" : ""}`}>
            <span className="connection-dot" aria-hidden="true" />
            {connectionError ? "API unavailable" : "State: Live Data"}
          </span>
        </div>
      </div>

      {isLoading ? (
        <LoadingState />
      ) : connectionError && predictions.length === 0 ? (
        <div className="empty-state error-state">
          <AlertCircle size={24} aria-hidden="true" />
          <h3>Prediction history is unavailable</h3>
          <p>Connect to the FastAPI backend to load your saved predictions.</p>
          <button className="secondary-button" type="button" onClick={onRetry}>
            <RefreshCw size={15} />
            Try again
          </button>
        </div>
      ) : filteredPredictions.length === 0 ? (
        <EmptyState filter={activeFilter} />
      ) : (
        <div className="prediction-list">
          {filteredPredictions.map((prediction) => (
            <PredictionCard
              key={prediction.id}
              prediction={prediction}
              busyAction={busyAction}
              onOutcomeChange={onOutcomeChange}
              onDelete={onDelete}
            />
          ))}
        </div>
      )}
    </section>
  );
}

function PredictionCard({
  prediction,
  busyAction,
  onOutcomeChange,
  onDelete,
}) {
  const isDeleting = busyAction === `${prediction.id}:delete`;
  const isMarkingRight = busyAction === `${prediction.id}:right`;
  const isMarkingWrong = busyAction === `${prediction.id}:wrong`;
  const isBusy = Boolean(busyAction);

  return (
    <article className="prediction-card">
      <div className="prediction-card-top">
        <div className="prediction-meta">
          <span className="game-chip">
            <span className="game-chip-icon" aria-hidden="true">✦</span>
            {prediction.game_title}
          </span>
          <span className="confidence-meta">{prediction.confidence}% confidence</span>
          <span className="check-date-meta">
            Check: {formatDate(prediction.check_date)}
          </span>
        </div>
        <OutcomeBadge outcome={prediction.outcome} />
      </div>

      <p className="prediction-statement">{prediction.prediction}</p>

      <section className="ai-challenge" aria-label="AI challenge">
        <div className="ai-challenge-heading">
          <Sparkles size={15} aria-hidden="true" />
          <span>AI Challenge</span>
        </div>
        <p>
          {typeof prediction.ai_challenge === "string" &&
          prediction.ai_challenge.trim()
            ? prediction.ai_challenge
            : "AI challenge not available yet"}
        </p>
      </section>

      <div className="prediction-card-actions">
        {prediction.outcome === "pending" ? (
          <div className="outcome-actions">
            <button
              className="outcome-action mark-right"
              type="button"
              onClick={() => onOutcomeChange(prediction.id, "right")}
              disabled={isBusy}
            >
              {isMarkingRight ? (
                <LoaderCircle className="spin" size={15} aria-hidden="true" />
              ) : (
                <CheckCircle2 size={15} aria-hidden="true" />
              )}
              {isMarkingRight ? "Saving…" : "Mark Right"}
            </button>
            <button
              className="outcome-action mark-wrong"
              type="button"
              onClick={() => onOutcomeChange(prediction.id, "wrong")}
              disabled={isBusy}
            >
              {isMarkingWrong ? (
                <LoaderCircle className="spin" size={15} aria-hidden="true" />
              ) : (
                <CircleX size={15} aria-hidden="true" />
              )}
              {isMarkingWrong ? "Saving…" : "Mark Wrong"}
            </button>
          </div>
        ) : (
          <span className="outcome-locked">
            <CircleDashed size={14} aria-hidden="true" />
            Outcome locked
          </span>
        )}

        <button
          className="delete-button"
          type="button"
          onClick={() => onDelete(prediction)}
          disabled={isBusy}
          aria-label={`Delete ${prediction.game_title} prediction`}
          title="Delete prediction"
        >
          {isDeleting ? (
            <LoaderCircle className="spin" size={16} aria-hidden="true" />
          ) : (
            <Trash2 size={16} aria-hidden="true" />
          )}
        </button>
      </div>
    </article>
  );
}

function OutcomeBadge({ outcome }) {
  const outcomeContent = {
    pending: { label: "Pending", Icon: CircleDashed },
    right: { label: "Right", Icon: CheckCircle2 },
    wrong: { label: "Wrong", Icon: CircleX },
  };
  const { label, Icon } = outcomeContent[outcome] ?? outcomeContent.pending;

  return (
    <span className={`outcome-badge outcome-${outcome}`}>
      <Icon size={13} aria-hidden="true" />
      {label}
    </span>
  );
}

function EmptyState({ filter }) {
  const message =
    filter === "all"
      ? "Your prediction history starts here."
      : `No ${filter} predictions to show.`;

  return (
    <div className="empty-state">
      <div className="empty-state-icon">
        <CircleDashed size={23} aria-hidden="true" />
      </div>
      <h3>{filter === "all" ? "No predictions yet" : "Nothing in this filter"}</h3>
      <p>{message}</p>
    </div>
  );
}

function LoadingState() {
  return (
    <div className="prediction-list" aria-label="Loading predictions" aria-live="polite">
      {[1, 2].map((item) => (
        <div className="prediction-skeleton" key={item}>
          <span className="skeleton-line skeleton-meta" />
          <span className="skeleton-line skeleton-title" />
          <span className="skeleton-line skeleton-body" />
          <span className="skeleton-line skeleton-action" />
        </div>
      ))}
      <span className="visually-hidden">Loading predictions</span>
    </div>
  );
}

function formatDate(dateValue) {
  if (!dateValue) {
    return "Date unavailable";
  }

  const [year, month, day] = dateValue.split("-").map(Number);
  const date = new Date(year, month - 1, day);
  if (Number.isNaN(date.getTime())) {
    return "Date unavailable";
  }

  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
  }).format(date);
}
