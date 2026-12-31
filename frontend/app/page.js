"use client";

import { useCallback, useEffect, useState } from "react";
import CreatePredictionForm from "@/components/create-prediction-form";
import DashboardHeader from "@/components/dashboard-header";
import FeedbackBanner from "@/components/feedback-banner";
import PredictionHistory from "@/components/prediction-history";
import Sidebar from "@/components/sidebar";
import StatsOverview from "@/components/stats-overview";
import {
  checkHealth,
  createPrediction,
  deletePrediction,
  getPredictions,
  getStats,
  updatePredictionOutcome,
} from "@/lib/api";

function getLocalDate() {
  const now = new Date();
  const timezoneOffset = now.getTimezoneOffset() * 60_000;
  return new Date(now.getTime() - timezoneOffset).toISOString().slice(0, 10);
}

export default function Home() {
  const [predictions, setPredictions] = useState([]);
  const [stats, setStats] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [connectionError, setConnectionError] = useState("");
  const [notice, setNotice] = useState(null);
  const [activeFilter, setActiveFilter] = useState("all");
  const [busyAction, setBusyAction] = useState(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const refreshDashboard = useCallback(async () => {
    try {
      const [health, nextPredictions, nextStats] = await Promise.all([
        checkHealth(),
        getPredictions(),
        getStats(),
      ]);

      if (health.status !== "ok") {
        throw new Error("The Called It API is not reporting a healthy status.");
      }

      setPredictions(nextPredictions);
      setStats(nextStats);
      setConnectionError("");
      return true;
    } catch (error) {
      setConnectionError(error.message);
      return false;
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      refreshDashboard();
    }, 0);
    return () => window.clearTimeout(timer);
  }, [refreshDashboard]);

  async function handleCreatePrediction(payload) {
    setIsSubmitting(true);
    setNotice(null);

    try {
      await createPrediction(payload);
      setNotice({
        type: "success",
        message: "Prediction locked in. Your dashboard is up to date.",
      });
      const refreshed = await refreshDashboard();
      if (!refreshed) {
        setNotice({
          type: "error",
          message: "Prediction saved, but the dashboard could not refresh. Try again.",
        });
      }
      return true;
    } catch (error) {
      setNotice({ type: "error", message: error.message });
      return false;
    } finally {
      setIsSubmitting(false);
    }
  }

  async function handleOutcomeChange(predictionId, outcome) {
    setBusyAction(`${predictionId}:${outcome}`);
    setNotice(null);

    try {
      const updatedPrediction = await updatePredictionOutcome(predictionId, outcome);
      setPredictions((current) =>
        current.map((prediction) =>
          prediction.id === predictionId ? updatedPrediction : prediction,
        ),
      );

      if (!(await refreshDashboard())) {
        setNotice({
          type: "error",
          message: "Outcome updated, but the dashboard could not refresh. Try again.",
        });
      } else {
        setNotice({
          type: "success",
          message: `Prediction marked ${outcome}.`,
        });
      }
    } catch (error) {
      setNotice({ type: "error", message: error.message });
    } finally {
      setBusyAction(null);
    }
  }

  async function handleDelete(prediction) {
    const confirmed = window.confirm(
      `Delete this ${prediction.game_title} prediction? This action cannot be undone.`,
    );
    if (!confirmed) {
      return;
    }

    setBusyAction(`${prediction.id}:delete`);
    setNotice(null);

    try {
      await deletePrediction(prediction.id);
      setPredictions((current) =>
        current.filter((item) => item.id !== prediction.id),
      );

      if (!(await refreshDashboard())) {
        setNotice({
          type: "error",
          message: "Prediction deleted, but the dashboard could not refresh. Try again.",
        });
      } else {
        setNotice({ type: "success", message: "Prediction deleted." });
      }
    } catch (error) {
      setNotice({ type: "error", message: error.message });
    } finally {
      setBusyAction(null);
    }
  }

  function handleSettingsNotice() {
    setNotice({
      type: "info",
      message: "Settings are not part of this milestone.",
    });
  }

  return (
    <div className="dashboard-shell">
      <Sidebar
        pendingCount={stats?.pending}
        onSettingsClick={handleSettingsNotice}
      />

      <div className="dashboard-main">
        <DashboardHeader onSettingsClick={handleSettingsNotice} />

        <main className="dashboard-content">
          {connectionError ? (
            <FeedbackBanner
              type="error"
              message={connectionError}
              actionLabel="Retry connection"
              onAction={refreshDashboard}
            />
          ) : null}

          {notice ? (
            <FeedbackBanner
              type={notice.type}
              message={notice.message}
              onDismiss={() => setNotice(null)}
            />
          ) : null}

          <StatsOverview stats={stats} isLoading={isLoading} />

          <div className="dashboard-grid">
            <CreatePredictionForm
              onSubmit={handleCreatePrediction}
              isSubmitting={isSubmitting}
            />
            <PredictionHistory
              predictions={predictions}
              activeFilter={activeFilter}
              onFilterChange={setActiveFilter}
              isLoading={isLoading}
              connectionError={connectionError}
              busyAction={busyAction}
              onOutcomeChange={handleOutcomeChange}
              onDelete={handleDelete}
              onRetry={refreshDashboard}
            />
          </div>
        </main>
      </div>
    </div>
  );
}
