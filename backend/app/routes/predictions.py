import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, status

from app.database import DatabaseClient, get_supabase_client
from app.models.prediction import (
    MessageResponse,
    PredictionCreate,
    PredictionOutcomeUpdate,
    PredictionResponse,
    StatsResponse,
)
from app.services.ai_challenge import generate_ai_challenge
from app.services.predictions import (
    SupabaseOperationError,
    create_prediction,
    delete_prediction,
    get_prediction_stats,
    list_predictions,
    update_prediction_ai_challenge,
    update_prediction_outcome,
)


logger = logging.getLogger(__name__)
router = APIRouter()
SupabaseDependency = Annotated[DatabaseClient, Depends(get_supabase_client)]
PredictionId = Annotated[int, Path(gt=0, le=9_223_372_036_854_775_807)]


@router.post(
    "/predictions",
    response_model=PredictionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_prediction_route(
    prediction: PredictionCreate,
    client: SupabaseDependency,
) -> dict:
    saved_prediction = create_prediction(client, prediction)
    fallback_prediction = {**saved_prediction, "ai_challenge": None}

    try:
        challenge = generate_ai_challenge(
            prediction=saved_prediction["prediction"],
            game_title=saved_prediction["game_title"],
            confidence=saved_prediction["confidence"],
        )
        if not challenge or not challenge.strip():
            return fallback_prediction

        updated_prediction = update_prediction_ai_challenge(
            client=client,
            prediction_id=saved_prediction["id"],
            ai_challenge=challenge.strip(),
        )
        if updated_prediction is None:
            logger.warning(
                "AI challenge could not be saved for prediction id %s.",
                saved_prediction["id"],
            )
            return fallback_prediction
        return updated_prediction
    except Exception as error:
        logger.warning(
            "AI challenge unavailable for prediction id %s (%s).",
            saved_prediction.get("id", "unknown"),
            type(error).__name__,
        )
        return fallback_prediction


@router.get("/predictions", response_model=list[PredictionResponse])
def list_predictions_route(client: SupabaseDependency) -> list[dict]:
    return list_predictions(client)


@router.patch("/predictions/{id}", response_model=PredictionResponse)
def update_prediction_route(
    id: PredictionId,
    update: PredictionOutcomeUpdate,
    client: SupabaseDependency,
) -> dict:
    prediction = update_prediction_outcome(client, id, update)
    if prediction is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Prediction with ID {id} was not found.",
        )
    return prediction


@router.delete("/predictions/{id}", response_model=MessageResponse)
def delete_prediction_route(
    id: PredictionId,
    client: SupabaseDependency,
) -> MessageResponse:
    was_deleted = delete_prediction(client, id)
    if not was_deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Prediction with ID {id} was not found.",
        )
    return MessageResponse(message=f"Prediction {id} was deleted.")


@router.get("/stats", response_model=StatsResponse)
def get_stats_route(client: SupabaseDependency) -> dict:
    return get_prediction_stats(client)
