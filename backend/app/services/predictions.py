import logging
from typing import Any

import httpx
from postgrest.exceptions import APIError

from app.database import DatabaseClient
from app.models.prediction import PredictionCreate, PredictionOutcomeUpdate


logger = logging.getLogger(__name__)


class SupabaseOperationError(Exception):
    """Raised when Supabase returns an error or an unexpected response."""


def _execute(query: Any) -> Any:
    try:
        return query.execute()
    except (APIError, httpx.HTTPError) as error:
        logger.exception("Supabase request failed")
        raise SupabaseOperationError from error


def _rows(response: Any) -> list[dict[str, Any]]:
    if not isinstance(response.data, list):
        raise SupabaseOperationError("Supabase returned an unexpected response.")
    return response.data


def create_prediction(
    client: DatabaseClient,
    prediction: PredictionCreate,
) -> dict[str, Any]:
    response = _execute(
        client.table("predictions")
        .insert(prediction.model_dump(mode="json"))
        .select("*")
    )
    rows = _rows(response)
    if len(rows) != 1:
        raise SupabaseOperationError("Supabase did not return the inserted prediction.")
    return rows[0]


def update_prediction_ai_challenge(
    client: DatabaseClient,
    prediction_id: int,
    ai_challenge: str,
) -> dict[str, Any] | None:
    response = _execute(
        client.table("predictions")
        .update({"ai_challenge": ai_challenge})
        .eq("id", prediction_id)
        .select("*")
    )
    rows = _rows(response)
    if not rows:
        return None
    if len(rows) != 1:
        raise SupabaseOperationError("Supabase returned multiple predictions for one ID.")
    return rows[0]


def list_predictions(client: DatabaseClient) -> list[dict[str, Any]]:
    response = _execute(
        client.table("predictions")
        .select("*")
        .order("created_at", desc=True)
    )
    return _rows(response)


def update_prediction_outcome(
    client: DatabaseClient,
    prediction_id: int,
    update: PredictionOutcomeUpdate,
) -> dict[str, Any] | None:
    response = _execute(
        client.table("predictions")
        .update(update.model_dump())
        .eq("id", prediction_id)
        .select("*")
    )
    rows = _rows(response)
    if not rows:
        return None
    if len(rows) != 1:
        raise SupabaseOperationError("Supabase returned multiple predictions for one ID.")
    return rows[0]


def delete_prediction(client: DatabaseClient, prediction_id: int) -> bool:
    response = _execute(
        client.table("predictions")
        .delete()
        .eq("id", prediction_id)
        .select("id")
    )
    rows = _rows(response)
    if len(rows) > 1:
        raise SupabaseOperationError("Supabase returned multiple predictions for one ID.")
    return bool(rows)


def get_prediction_stats(client: DatabaseClient) -> dict[str, int | float]:
    response = _execute(
        client.table("predictions")
        .select("outcome,confidence")
    )
    rows = _rows(response)

    pending_count = 0
    right_count = 0
    wrong_count = 0
    finished_confidences: list[int] = []

    for row in rows:
        outcome = row.get("outcome")
        if outcome == "pending":
            pending_count += 1
        elif outcome in {"right", "wrong"}:
            if not isinstance(row.get("confidence"), int):
                raise SupabaseOperationError("Supabase returned an invalid confidence value.")
            finished_confidences.append(row["confidence"])
            if outcome == "right":
                right_count += 1
            else:
                wrong_count += 1
        else:
            raise SupabaseOperationError("Supabase returned an invalid prediction outcome.")

    finished_count = right_count + wrong_count
    accuracy = right_count / finished_count * 100 if finished_count else 0.0
    average_confidence = (
        sum(finished_confidences) / finished_count if finished_count else 0.0
    )

    return {
        "total": len(rows),
        "pending": pending_count,
        "right": right_count,
        "wrong": wrong_count,
        "accuracy": accuracy,
        "average_confidence": average_confidence,
    }
