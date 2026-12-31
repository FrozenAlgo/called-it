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
from app.services.predictions import (
    SupabaseOperationError,
    create_prediction,
    delete_prediction,
    get_prediction_stats,
    list_predictions,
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
    return create_prediction(client, prediction)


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
