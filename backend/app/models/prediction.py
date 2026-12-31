from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PredictionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prediction: str
    confidence: int = Field(strict=True, ge=50, le=100)
    check_date: date
    game_title: str

    @field_validator("prediction", "game_title")
    @classmethod
    def require_non_whitespace(cls, value: str) -> str:
        stripped_value = value.strip()
        if not stripped_value:
            raise ValueError("This field cannot be blank.")
        return stripped_value


class PredictionOutcomeUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Literal["right", "wrong"]


class PredictionResponse(BaseModel):
    id: int
    prediction: str
    confidence: int
    check_date: date
    outcome: Literal["pending", "right", "wrong"]
    ai_challenge: Optional[str]
    created_at: datetime
    game_title: str


class StatsResponse(BaseModel):
    total: int
    pending: int
    right: int
    wrong: int
    accuracy: float
    average_confidence: float


class MessageResponse(BaseModel):
    message: str
