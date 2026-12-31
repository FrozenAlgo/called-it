"use client";

import { useState } from "react";
import { LoaderCircle, LockKeyhole, Zap } from "lucide-react";

const gameOptions = ["Dota 2", "Valorant", "Counter-Strike 2"];

export default function CreatePredictionForm({ onSubmit, isSubmitting }) {
  const [prediction, setPrediction] = useState("");
  const [gameChoice, setGameChoice] = useState("Counter-Strike 2");
  const [customGameTitle, setCustomGameTitle] = useState("");
  const [confidence, setConfidence] = useState(75);
  const [checkDate, setCheckDate] = useState("");
  const [validationMessage, setValidationMessage] = useState("");

  async function handleSubmit(event) {
    event.preventDefault();
    setValidationMessage("");

    const trimmedPrediction = prediction.trim();
    const trimmedGameTitle =
      gameChoice === "Other" ? customGameTitle.trim() : gameChoice.trim();

    if (!trimmedPrediction || !trimmedGameTitle || !checkDate) {
      setValidationMessage("Add a prediction, game title, and check date to continue.");
      return;
    }

    const saved = await onSubmit({
      prediction: trimmedPrediction,
      confidence: Number(confidence),
      check_date: checkDate,
      game_title: trimmedGameTitle,
    });

    if (saved) {
      setPrediction("");
      setGameChoice("Counter-Strike 2");
      setCustomGameTitle("");
      setConfidence(75);
      setCheckDate("");
    }
  }

  return (
    <section className="create-card" aria-labelledby="create-title">
      <div className="create-heading">
        <h2 id="create-title">
          <Zap size={19} aria-hidden="true" />
          Create Prediction
        </h2>
        <p>Lock in a falsifiable call and set your confidence before the match begins.</p>
      </div>

      <form className="prediction-form" onSubmit={handleSubmit} noValidate>
        <div className="field-group">
          <label htmlFor="prediction">Prediction statement</label>
          <textarea
            id="prediction"
            name="prediction"
            value={prediction}
            onChange={(event) => setPrediction(event.target.value)}
            placeholder="Name a team, event, and result you can verify later"
            rows={3}
            maxLength={1200}
            required
            aria-describedby={validationMessage ? "form-validation" : undefined}
          />
        </div>

        <div className="field-group">
          <label htmlFor="game-title">Esports title</label>
          <select
            id="game-title"
            name="game_title"
            value={gameChoice}
            onChange={(event) => setGameChoice(event.target.value)}
          >
            {gameOptions.map((game) => (
              <option key={game} value={game}>{game}</option>
            ))}
            <option value="Other">Other</option>
          </select>
          {gameChoice === "Other" ? (
            <input
              className="custom-game-input"
              type="text"
              name="custom_game_title"
              value={customGameTitle}
              onChange={(event) => setCustomGameTitle(event.target.value)}
              placeholder="Enter a game title"
              maxLength={120}
              required
              aria-label="Custom game title"
            />
          ) : null}
        </div>

        <div className="field-group confidence-field">
          <div className="range-heading">
            <label htmlFor="confidence">Confidence level</label>
            <span className="confidence-number">{confidence}%</span>
          </div>
          <input
            id="confidence"
            name="confidence"
            type="range"
            min="50"
            max="100"
            step="1"
            value={confidence}
            onChange={(event) => setConfidence(event.target.value)}
            style={{
              "--range-fill": `${((Number(confidence) - 50) / 50) * 100}%`,
            }}
            aria-valuetext={`${confidence}% confidence`}
          />
          <div className="range-captions">
            <span>50% Toss-up</span>
            <span>100% Certain</span>
          </div>
        </div>

        <div className="field-group">
          <label htmlFor="check-date">Check date</label>
          <input
            id="check-date"
            name="check_date"
            type="date"
            value={checkDate}
            onChange={(event) => setCheckDate(event.target.value)}
            required
          />
        </div>

        {validationMessage ? (
          <p className="form-validation" id="form-validation" role="alert">
            {validationMessage}
          </p>
        ) : null}

        <button
          className="submit-button"
          type="submit"
          disabled={isSubmitting}
        >
          {isSubmitting ? (
            <LoaderCircle className="spin" size={17} aria-hidden="true" />
          ) : (
            <LockKeyhole size={16} aria-hidden="true" />
          )}
          {isSubmitting ? "Saving prediction…" : "Lock in prediction"}
        </button>
      </form>
    </section>
  );
}
